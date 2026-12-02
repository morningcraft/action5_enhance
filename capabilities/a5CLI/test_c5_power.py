from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import c5_power


class CameraPowerTests(unittest.TestCase):
    def test_idle_photo_or_video_permits_check_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            for mode in (1, 5):
                with self.subTest(mode=mode), patch.multiple(c5_power, RUN=path, LIFECYCLE=path/'index.json',
                    require_usb_root=Mock(), operation_lock=lambda: nullcontext(), require_no_probe_recording=Mock(),
                    NativeCamera=lambda: Mock(mode_profile=lambda: mode, record_state=lambda: 3,
                                              capture_state=lambda: 0), native_processes=lambda: ('1', '2'),
                    media_writers=lambda _: ()), patch.object(c5_power.subprocess, 'run') as execute:
                    self.assertEqual(c5_power.shutdown(check=True)['mode_profile'], mode)
                    execute.assert_not_called()

    def test_recording_or_files_still_open_refuse_shutdown(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            for state, files in ((1, ()), (3, ('recording.mp4',))):
                with self.subTest(state=state), patch.multiple(c5_power, RUN=path, LIFECYCLE=path/'index.json',
                    require_usb_root=Mock(), operation_lock=lambda: nullcontext(), require_no_probe_recording=Mock(),
                    NativeCamera=lambda: Mock(mode_profile=lambda: 1, record_state=lambda: state),
                    native_processes=lambda: ('1', '2'), media_writers=lambda _: files
                ), patch.object(c5_power.subprocess, 'run') as execute:
                    with self.assertRaises(RuntimeError):
                        c5_power.shutdown()
                    execute.assert_not_called()

    def test_schedule_and_commit_both_require_an_idle_read(self):
        with patch.multiple(c5_power, require_usb_root=Mock(), operation_lock=lambda: nullcontext(),
                            idle_profile=Mock(return_value=5)), patch.object(c5_power.subprocess, 'run') as execute:
            self.assertEqual(c5_power.shutdown()['status'], 'scheduled')
            self.assertIn('--on-active=2s', execute.call_args.args[0])
            self.assertEqual(c5_power.shutdown(commit=True)['status'], 'request_accepted')
            self.assertEqual(execute.call_args.args[0], ['/bin/systemctl', '--no-block', 'poweroff'])
            self.assertEqual(c5_power.idle_profile.call_count, 2)


if __name__ == '__main__':
    unittest.main()
