"""Offline contracts for the read-only preparation USB classifier."""
import plistlib
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'foundation/prep'))
import usb_state

PROFILE = {'model': 'qcs8550_ac204', 'usb': {'vendorId': 0x2CA3, 'productId': 0x0025}}
SERIAL = 'A1B2C3D4'


def inventory(mode='none', ordinary=None, edl=None, qdl=None, devices=None):
    return {'mode': mode, 'ordinary': ordinary or [], 'edl': edl or [],
            'qdl': qdl or [], 'devices': devices or []}


class UsbInventoryTests(unittest.TestCase):
    def test_plist_inventory_keeps_location_and_separates_900e(self):
        payload = [{'USB Product Name': 'OsmoAction5pro_SN:' + SERIAL, 'idVendor': 0x2CA3,
                    'idProduct': 0x0025, 'USB Serial Number': '123456789ABCDEF', 'locationID': 0x01240000},
                   {'USB Product Name': 'QDL', 'idVendor': 0x05C6, 'idProduct': 0x900E}]
        calls = []
        def runner(command, **_kwargs):
            calls.append(command)
            return 0, plistlib.dumps(payload).decode()
        result = usb_state.inventory(PROFILE, 'darwin', runner)
        self.assertEqual(result['mode'], 'multiple')
        self.assertEqual(result['ordinary'][0]['location'], '01240000')
        self.assertEqual(result['ordinary'][0]['serial'], SERIAL)
        self.assertEqual(len(result['qdl']), 1)
        self.assertEqual(calls[0], ['/usr/sbin/ioreg', '-a', '-p', 'IOUSB', '-r', '-c', 'IOUSBHostDevice', '-d', '1'])

    def test_text_fallback(self):
        text = '''+-o QUSB_BULK_CID:0437_SN:A1B2C3D4@01110000\n  | "idVendor" = 1478\n  | "idProduct" = 36872\n  | "USB Serial Number" = "123456789ABCDEF"\n'''
        replies = iter([(1, 'bad plist'), (0, text)])
        result = usb_state.inventory(PROFILE, 'darwin', lambda *_args, **_kwargs: next(replies))
        self.assertEqual(result['mode'], 'edl')
        self.assertEqual(result['edl'], [{'serial': SERIAL, 'location': '01110000', 'cid': '0437'}])

    def test_no_runner_with_tools_hidden_does_not_execute_a_host_probe(self):
        with (mock.patch.object(usb_state.shutil, 'which', return_value=None),
              mock.patch.object(usb_state.subprocess, 'run', side_effect=AssertionError('must not run'))):
            result = usb_state.inventory(PROFILE, 'darwin')
        self.assertEqual(result['mode'], 'none')


class UsbStatusTests(unittest.TestCase):
    def test_fixture_observations_never_run_host_commands(self):
        result = usb_state.status(PROFILE, inventory=inventory('qdl', qdl=[{}]),
                                  runner=lambda *_args, **_kwargs: self.fail('host probe'))
        self.assertEqual(result['state'], 'qdl-900e')
        self.assertNotEqual(result['state'], 'edl-9008')

    def test_target_adb_requires_the_camera_model_and_selected_usb(self):
        normal = inventory('ordinary', ordinary=[{'serial': SERIAL}])
        ready = usb_state.status(PROFILE, SERIAL, normal,
                                 'List of devices attached\nadb device product:qcs8550_ac204\n')
        self.assertEqual(ready['state'], 'adb-ready')
        phone = usb_state.status(PROFILE, SERIAL, normal,
                                 'List of devices attached\nphone device product:other\n')
        self.assertEqual(phone['state'], 'dji-normal-no-adb')

    def test_modes_and_authorization_hint(self):
        self.assertEqual(usb_state.status(PROFILE, inventory=inventory('edl', edl=[{}]))['state'], 'edl-9008')
        self.assertEqual(usb_state.status(PROFILE, inventory=inventory('none'))['state'], 'absent')
        self.assertEqual(usb_state.status(PROFILE, inventory=inventory('none'),
                         fastboot_text='xyz fastboot\n')['state'], 'fastboot-ready')
        normal = inventory('ordinary', ordinary=[{'serial': SERIAL}])
        prompted = usb_state.status(PROFILE, SERIAL, normal, auth_log='tccd USB accessory denied')
        self.assertIn('允许', prompted['authorization_hint'])


if __name__ == '__main__':
    unittest.main()
