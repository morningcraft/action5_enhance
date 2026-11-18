import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import c5_camera_control as control


MAIN = '/mnt/media_rw/emulated/DCIM/DJI_001/DJI_0001_D.MP4'
PROXY = MAIN.replace('.MP4', '.LRF')
PIDS = ('20', '30')


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.camera = Mock(spec=control.NativeCamera)
        self.camera.mode_profile.return_value = control.VIDEO_PROFILE
        self.camera.record_state.return_value = control.RECORD_IDLE
        self.camera.start.return_value = 0
        self.camera.stop.return_value = 0
        for name in ('require_usb_root', 'require_no_probe_recording',
                     'require_writable_storage', 'require_same_services', 'media_writers',
                     'media_receipts', 'time.sleep'):
            replacement = patch(f'c5_camera_control.{name}')
            self.addCleanup(replacement.stop)
            setattr(self, name.rsplit('.', 1)[-1], replacement.start())
        self.media_writers.return_value = []
        self.receipt = [{'path': MAIN, 'bytes': 16384}]
        self.media_receipts.return_value = self.receipt

    def run_control(self, action):
        return control.control_recording(action, self.camera, PIDS)

    def test_start_waits_for_native_state_and_payload(self):
        self.camera.record_state.side_effect = [3, 3, 3, 1, 1]
        self.media_writers.side_effect = [[], [], [PROXY], [MAIN, PROXY]]
        self.media_receipts.side_effect = [[], self.receipt]
        self.assertEqual(self.run_control('start'), ('recording', self.receipt))
        self.require_writable_storage.assert_called_once_with()
        self.camera.start.assert_called_once_with()
        self.camera.stop.assert_not_called()
        self.media_receipts.assert_called_with([MAIN])

    def test_start_is_idempotent_when_active(self):
        self.camera.record_state.return_value = control.RECORDING
        self.media_writers.return_value = [MAIN]
        self.assertEqual(self.run_control('start'), ('already_recording', self.receipt))
        self.camera.start.assert_not_called()

    def test_wrong_mode_and_unwritable_storage_prevent_start(self):
        self.camera.mode_profile.return_value = control.PHOTO_PROFILE
        with self.assertRaisesRegex(control.ControlError, 'ordinary Video'):
            self.run_control('start')
        self.camera.mode_profile.return_value = control.VIDEO_PROFILE
        self.require_writable_storage.side_effect = control.ControlError('no writable native storage')
        with self.assertRaisesRegex(control.ControlError, 'no writable native storage'):
            self.run_control('start')
        self.camera.start.assert_not_called()

    def test_loss_of_usb_or_new_probe_owner_prevents_start(self):
        self.require_usb_root.side_effect = control.ControlError('USB disconnected')
        with self.assertRaisesRegex(control.ControlError, 'USB disconnected'):
            self.run_control('start')
        self.require_usb_root.side_effect = None
        self.require_no_probe_recording.side_effect = control.ControlError('probe owns camera')
        with self.assertRaisesRegex(control.ControlError, 'probe owns camera'):
            self.run_control('start')
        self.camera.start.assert_not_called()

    def test_state_change_or_new_writer_prevents_duplicate_start(self):
        self.camera.record_state.side_effect = [3, 1]
        with self.assertRaisesRegex(control.ControlError, 'state changed'):
            self.run_control('start')
        self.camera.record_state.side_effect = None
        self.media_writers.side_effect = [[], [MAIN]]
        with self.assertRaisesRegex(control.ControlError, 'pipeline is busy'):
            self.run_control('start')
        self.camera.start.assert_not_called()

    def test_stop_waits_for_idle_and_all_writer_descriptors_to_close(self):
        self.camera.record_state.side_effect = [1, 1, 1, 3, 3]
        self.media_writers.side_effect = [[MAIN, PROXY], [MAIN, PROXY], [PROXY], []]
        self.assertEqual(self.run_control('stop'), ('stopped', self.receipt))
        self.camera.stop.assert_called_once_with()
        self.camera.start.assert_not_called()
        self.media_receipts.assert_called_once_with([MAIN])
        self.assertEqual(self.sleep.call_count, 2)

    def test_stop_while_idle_is_idempotent(self):
        self.assertEqual(self.run_control('stop'), ('already_stopped', []))
        self.camera.stop.assert_not_called()

    def test_stop_needs_a_writable_native_mp4(self):
        self.camera.record_state.return_value = control.RECORDING
        self.media_writers.return_value = [PROXY, '/tmp/random.mp4']
        with self.assertRaisesRegex(control.ControlError, 'active ordinary MP4'):
            self.run_control('stop')
        self.camera.stop.assert_not_called()

    def test_accepted_stop_with_missing_output_is_reported(self):
        self.camera.record_state.side_effect = [1, 1, 3]
        self.media_writers.side_effect = [[MAIN], [MAIN], []]
        self.media_receipts.return_value = []
        with self.assertRaisesRegex(control.ControlError, 'closed MP4 could not be verified'):
            self.run_control('stop')
        self.camera.stop.assert_called_once_with()

    def test_restart_during_start_prevents_confirming_a_different_recording(self):
        self.require_same_services.side_effect = [None, control.ControlError('services changed')]
        with self.assertRaisesRegex(control.ControlError, 'services changed'):
            self.run_control('start')
        self.camera.start.assert_called_once_with()
        self.camera.stop.assert_not_called()


class DeviceGuardsTests(unittest.TestCase):
    def test_lock_serializes_mutations_and_releases_after_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(control, 'LOCK', Path(directory, 'camera.lock')):
                with self.assertRaisesRegex(RuntimeError, 'simulated native failure'):
                    with control.operation_lock():
                        with self.assertRaisesRegex(control.ControlError, 'another C5'):
                            with control.operation_lock():
                                self.fail('simultaneous operations entered the lock')
                        raise RuntimeError('simulated native failure')
                with control.operation_lock():
                    pass

    def test_media_writers_excludes_readers_and_keeps_deleted_writers(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            fd_dir = proc / '20/fd'
            info_dir = proc / '20/fdinfo'
            fd_dir.mkdir(parents=True)
            info_dir.mkdir()
            deleted = PROXY + ' (deleted)'
            for index, target, access in [('4', MAIN, os.O_RDWR), ('5', PROXY, os.O_RDONLY),
                                          ('6', deleted, os.O_WRONLY), ('7', '/tmp/log', os.O_RDWR)]:
                (fd_dir / index).symlink_to(target)
                (info_dir / index).write_text(f'pos:\t0\nflags:\t{access:o}\n')
            with patch.object(control, 'PROC_ROOT', proc):
                self.assertEqual(control.media_writers(('20',)), sorted((MAIN, deleted)))
                self.assertEqual(control.main_media(control.media_writers(('20',))), [MAIN])

    def test_storage_must_be_a_real_writable_mount(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            root = proc / 'storage'
            (root / 'DCIM').mkdir(parents=True)
            with patch.multiple(control, PROC_ROOT=proc, MEDIA_ROOTS=(root,)):
                for mode in ('ro', 'rw'):
                    (proc / 'mounts').write_text(f'/dev/test {root} ext4 {mode},relatime 0 0\n')
                    if mode == 'ro':
                        with self.assertRaisesRegex(control.ControlError, 'no writable native'):
                            control.require_writable_storage()
                    else:
                        control.require_writable_storage()


if __name__ == '__main__':
    unittest.main()
