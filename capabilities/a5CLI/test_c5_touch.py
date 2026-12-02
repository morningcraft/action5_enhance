import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import c5_touch as touch


class TouchTest(unittest.TestCase):
    def test_rejects_invalid_gesture_before_any_device_access(self):
        bad_arguments = (
            'rear tap 400 1', 'rear tap 1 712', 'front tap -1 1',
            'front swipe 1 1 342 341', 'front swipe 1 1 1 1',
            'front swipe 1 1 2 2 1201', 'front long-press 1 1 499',
            'front tap 1 1 500',
        )
        for arguments in bad_arguments:
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    touch.main(arguments.split())
                self.assertEqual(error.exception.code, 2)

    def test_resolves_input_name_across_boot_event_indexes(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(touch, 'INPUT', Path(directory)):
            def input_name(event, name):
                path = Path(directory) / event / 'device' / 'name'
                path.parent.mkdir(parents=True)
                path.write_text(name, encoding='ascii')

            input_name('event4', 'fts_ts_3269')
            input_name('event6', 'fts_ts')
            input_name('event8', 'virtual_key')
            self.assertEqual(touch.select_panel('fts_ts'), Path('/dev/input/event6'))
            self.assertEqual(touch.select_panel('fts_ts_3269'), Path('/dev/input/event4'))
            input_name('event10', 'fts_ts')
            with self.assertRaisesRegex(touch.TouchError, 'exactly one'):
                touch.select_panel('fts_ts')

    def test_usb_or_target_display_state_refuses_input(self):
        connection = touch.Connection('card0-DSI-2')
        with patch.object(touch.LIBC, 'poll', return_value=0), patch.object(touch, 'read_value') as read:
            read.return_value = 'not attached'
            with self.assertRaisesRegex(touch.TouchError, 'active direct USB'):
                connection.check()
            read.side_effect = ('configured', 'Off')
            with self.assertRaisesRegex(touch.TouchError, 'selected display'):
                connection.check()
            read.side_effect = ('configured', 'On', 'connected')
            connection.check()
            connection.stop(None, None)
            with self.assertRaisesRegex(touch.TouchError, 'connection closed'):
                connection.check()

    def test_releases_on_disconnect_during_touch(self):
        connection = Mock()
        connection.wait_until.side_effect = touch.TouchError('USB disconnected')
        with patch.object(touch, 'contact_shape', return_value=[]), patch.object(touch, 'require_idle_panel'), \
                patch.object(touch, 'send_frame') as send:
            with self.assertRaisesRegex(touch.TouchError, 'USB disconnected'):
                touch.perform(42, (200, 330, None, None, 800), connection)
            self.assertEqual(send.call_count, 2)
            send.assert_called_with(42, touch.RELEASE)

    def test_releases_after_partial_down_failure(self):
        with patch.object(touch, 'contact_shape', return_value=[]), patch.object(touch, 'require_idle_panel'), \
                patch.object(touch, 'send_frame') as send:
            send.side_effect = [touch.TouchError('incomplete panel input write'), None]
            with self.assertRaisesRegex(touch.TouchError, 'incomplete'):
                touch.perform(42, (200, 330, None, None, 120), Mock())
            self.assertEqual(send.call_count, 2)
            send.assert_called_with(42, touch.RELEASE)

    def test_swipe_reaches_endpoint_and_releases(self):
        with patch.object(touch, 'contact_shape', return_value=[]), patch.object(touch, 'require_idle_panel'), \
                patch.object(touch, 'send_frame') as send:
            touch.perform(42, (1, 340, 250, 1, 280), Mock())
            self.assertEqual(send.call_count, 10)
            self.assertEqual(send.call_args_list[-2].args[1], (
                (touch.EV_ABS, touch.ABS_MT_POSITION_X, 250),
                (touch.EV_ABS, touch.ABS_MT_POSITION_Y, 1), touch.SYNC,
            ))
            send.assert_called_with(42, touch.RELEASE)

    def test_active_physical_touch_refuses_all_writes(self):
        with patch.object(touch, 'contact_shape', return_value=[]), \
                patch.object(touch, 'axis_range', return_value=(0, 2)), \
                patch.object(touch, 'read_input') as ioctl, patch.object(touch, 'send_frame') as send:
            def read_slots(fd, request, tracking):
                self.assertEqual(tracking[0], touch.ABS_MT_TRACKING_ID)
                tracking[1:] = [-1, 14, -1]

            ioctl.side_effect = read_slots
            with self.assertRaisesRegex(touch.TouchError, 'already has an active touch'):
                touch.perform(42, (200, 330, None, None, 120), Mock())
            send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
