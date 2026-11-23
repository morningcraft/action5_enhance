"""P1 regression tests for the native worker's owned-process cleanup path."""
import contextlib
import io
import os
from pathlib import Path
import selectors
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'foundation/runtime'))
from capability_slots import Executor


class ExitedAfterWait:
    """Models the macOS zombie interleaving without relying on host timing."""
    pid=424242
    stdin=None
    stdout=None

    def __init__(self):self.waits=[];self.exited=False
    def poll(self):return 1 if self.exited else None
    def wait(self,timeout=None):self.waits.append(timeout);self.exited=True;return 1


class StillLive:
    pid=424243
    stdin=None
    stdout=None

    def poll(self):return None
    def wait(self,timeout=None):raise subprocess.TimeoutExpired('worker',timeout)


def bare_executor(process, folder):
    executor=Executor.__new__(Executor)
    executor.process=process
    executor.files=[]
    executor.maps=[]
    executor.selector=selectors.DefaultSelector()
    executor.folder=Path(folder)
    executor._resources_closed=False
    executor._scratch_removed=False
    executor._close_lock=threading.RLock()
    return executor


class ExecutorCleanupTests(unittest.TestCase):
    def test_permission_error_for_exited_unreaped_child_is_confirmed_by_wait(self):
        with tempfile.TemporaryDirectory() as folder:
            worker=ExitedAfterWait();executor=bare_executor(worker,folder)
            with patch('capability_slots.os.killpg',side_effect=PermissionError(1,'Operation not permitted')):
                executor.close()
            self.assertEqual(len(worker.waits),1)
            executor.close()  # Resource cleanup is idempotent after reaping.
            self.assertFalse(Path(folder).exists())

    def test_live_permission_error_is_not_swallowed_or_cleaned_as_dead(self):
        folder=tempfile.TemporaryDirectory()
        try:
            executor=bare_executor(StillLive(),folder.name)
            with patch('capability_slots.os.killpg',side_effect=PermissionError(1,'Operation not permitted')):
                with self.assertRaises(PermissionError):executor.abort()
            with patch('capability_slots.os.killpg',side_effect=PermissionError(1,'Operation not permitted')):
                with self.assertRaises(PermissionError):executor.close()
            self.assertTrue(Path(folder.name).exists())
        finally:folder.cleanup()

    def test_real_exited_process_is_reaped_without_prior_poll_or_wait(self):
        # The original macOS review repro: leave os._exit() as a zombie, then
        # clean it through Executor rather than assuming killpg's errno.
        with tempfile.TemporaryDirectory() as folder:
            process=subprocess.Popen([sys.executable,'-c','import os;os._exit(1)'],start_new_session=True)
            time.sleep(.03)  # Deliberately do not call process.poll()/wait().
            executor=bare_executor(process,folder)
            executor.close()
            self.assertIsNotNone(process.returncode)
            self.assertFalse(Path(folder).exists())

    def test_repeated_exited_cleanup_has_no_thread_permission_error_or_unraisable(self):
        stderr=io.StringIO();reported=[];original=threading.excepthook
        def capture(args):reported.append(args)
        threading.excepthook=capture
        try:
            with contextlib.redirect_stderr(stderr):
                for _ in range(16):
                    with tempfile.TemporaryDirectory() as folder:
                        executor=bare_executor(ExitedAfterWait(),folder)
                        with patch('capability_slots.os.killpg',side_effect=PermissionError(1,'Operation not permitted')):
                            thread=threading.Thread(target=executor.close)
                            thread.start();thread.join(1)
                            self.assertFalse(thread.is_alive())
        finally:threading.excepthook=original
        self.assertEqual(reported,[])
        self.assertNotIn('PermissionError',stderr.getvalue())
        self.assertNotIn('unraisable',stderr.getvalue().lower())

    def test_concurrent_close_serializes_owned_reap_and_scratch_removal(self):
        with tempfile.TemporaryDirectory() as folder:
            worker=ExitedAfterWait();executor=bare_executor(worker,folder);errors=[]
            with patch('capability_slots.os.killpg',side_effect=PermissionError(1,'Operation not permitted')):
                threads=[threading.Thread(target=lambda: self._close_in_thread(executor,errors)) for _ in range(12)]
                for thread in threads:thread.start()
                for thread in threads:thread.join(1);self.assertFalse(thread.is_alive())
            self.assertEqual(errors,[])
            self.assertEqual(len(worker.waits),12)
            self.assertFalse(Path(folder).exists())

    @staticmethod
    def _close_in_thread(executor, errors):
        try:executor.close()
        except BaseException as error:errors.append(error)


if __name__=='__main__':unittest.main()
