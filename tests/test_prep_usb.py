"""Offline tests for foundation/prep/usb_devices.py."""
import os
from pathlib import Path
import sys
import unittest
import json
from unittest import mock

import prep_support as support
from prep_support import PREP, usb_devices


def load(name):
    import importlib
    return importlib.import_module(name)


class ProfileTests(unittest.TestCase):
    def test_repository_profile_pins_model_and_usb_ids(self):
        profile = load('usb_devices').load_profile()
        self.assertEqual(profile['model'], 'qcs8550_ac204')
        self.assertTrue(profile['id'].startswith('ac204-'))
        self.assertTrue(profile['kernel'])
        self.assertEqual(load('usb_devices').ordinary_ids(profile), (0x2CA3, 0x0025))

    def test_profile_override_path_and_environment(self):
        profile = support.PROFILE
        with mock.patch.dict(os.environ, {'A5_PREP_PROFILE': str(support.REPO / 'foundation/runtime/profile.json')}):
            self.assertEqual(load('usb_devices').load_profile()['id'], profile['id'])
        with mock.patch.dict(os.environ, {'A5_PREP_PROFILE': '/nonexistent/profile.json'}):
            with self.assertRaisesRegex(usb_devices.UsbError, 'not found'):
                load('usb_devices').load_profile()

    def test_missing_profile_is_rejected(self):
        with mock.patch.object(usb_devices, 'PROFILE_PATH', Path('/nonexistent/profile.json')):
            with self.assertRaises(usb_devices.UsbError):
                load('usb_devices').load_profile()

    def test_ordinary_ids_fall_back_to_the_model_constant(self):
        self.assertEqual(load('usb_devices').ordinary_ids({}), (0x2CA3, 0x0025))
        self.assertEqual(load('usb_devices').ordinary_ids(
            {'usb': {'vendorId': 1, 'productId': 2}}), (1, 2))


class DiscoverTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(usb_devices, '_string',
                                    staticmethod(lambda device, index: device.product_name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_edl_and_ordinary_are_classified_separately(self):
        result = load('usb_devices').discover([
            support.FakeUsbDevice(0x05C6, 0x9008, 'QUSB_BULK_CID:0437_SN:A1B2C3D4'),
            support.FakeUsbDevice(0x2CA3, 0x0025, 'OsmoAction5pro_SN:A1B2C3D4'),
        ])
        self.assertEqual(result['mode'], 'multiple')
        self.assertEqual(result['edl'],
                         [{'serial': 'A1B2C3D4', 'cid': '0437'}])
        self.assertEqual(result['ordinary'], [{'serial': 'A1B2C3D4'}])

    def test_unrelated_devices_are_ignored(self):
        result = load('usb_devices').discover([support.FakeUsbDevice(0x05E3, 0x0625, 'USB3.2 Hub')])
        self.assertEqual(result, {'mode': 'none', 'ordinary': [], 'edl': []})

    def test_incomplete_descriptor_still_reports_the_mode(self):
        result = load('usb_devices').discover([support.FakeUsbDevice(0x05C6, 0x9008, '')])
        self.assertEqual(result['mode'], 'edl')
        self.assertEqual(result['edl'], [{'serial': None, 'cid': None}])

    def test_profile_ids_drive_normal_mode_detection(self):
        devices = [support.FakeUsbDevice(0x2CA3, 0x0025, 'OsmoAction5pro_SN:A1B2C3D4')]
        self.assertEqual(load('usb_devices').discover(devices)['mode'], 'ordinary')
        self.assertEqual(load('usb_devices').discover(devices, ids=(0x1111, 0x2222))['mode'], 'none')

    def test_missing_pyusb_is_a_clear_dependency_error(self):
        with mock.patch.dict(sys.modules, {'usb': None}):
            with self.assertRaisesRegex(usb_devices.UsbDependencyError, 'pip install pyusb'):
                load('usb_devices').discover()
            status = load('usb_devices').dependency_status()
        self.assertFalse(status['pyusb'])
        self.assertIn('pip install pyusb', status['error'])


class IdentityRuleTests(unittest.TestCase):
    def test_require_edl_checks_identity_and_singletons(self):
        module = load('usb_devices')
        inventory = support.make_inventory('edl', edl=[{'serial': 'A1B2C3D4', 'cid': '0437'}])
        self.assertEqual(module.require_edl('A1B2C3D4', inventory)['serial'], 'A1B2C3D4')
        with self.assertRaisesRegex(module.UsbError, 'identity'):
            module.require_edl('DEADBEEF', inventory)
        with self.assertRaisesRegex(module.UsbError, 'no 9008'):
            module.require_edl('A1B2C3D4', support.make_inventory(
                'ordinary', ordinary=[{'serial': 'A1B2C3D4'}]))
        with self.assertRaisesRegex(module.UsbError, 'multiple'):
            module.require_edl('A1B2C3D4', support.make_inventory(
                'multiple', edl=[{'serial': 'A1B2C3D4'}]))

    def test_root_adb_requires_the_exact_product_model(self):
        module = load('usb_devices')
        output = ('List of devices attached\n'
                  '123456789ABCDEF device usb:17891328X product:qcs8550_ac204 transport_id:1\n'
                  '000000000000000 device usb:1 product:other_device transport_id:2\n')
        self.assertEqual(module.require_root_adb(output, 'qcs8550_ac204'),
                         {'serial': '123456789ABCDEF', 'transport': '1', 'usb': '17891328X'})
        self.assertIsNone(module.require_root_adb('List of devices attached\n', 'qcs8550_ac204'))
        with self.assertRaisesRegex(module.UsbError, 'model'):
            module.require_root_adb(output, '')
        with self.assertRaisesRegex(module.UsbError, 'multiple'):
            module.require_root_adb(output + output.splitlines()[1] + '\n', 'qcs8550_ac204')
        # After an engineering reboot adb may omit product; the selected USB
        # location is still sufficient to bind the Root transport.
        no_product = ('List of devices attached\n'
                      '123456789ABCDEF device usb:17891328X transport_id:1\n')
        self.assertEqual(module.require_root_adb(no_product, 'qcs8550_ac204',
                                                 expected_usb='01110000'),
                         {'serial': '123456789ABCDEF', 'transport': '1', 'usb': '17891328X'})

    def test_target_requires_serial_and_cid(self):
        module = load('usb_devices')
        target = module.target_from_record({'serial': 'A1B2C3D4', 'cid': '0437',
                                            'location': '01110000'})
        self.assertEqual(target.as_dict(), {'product': 'QUSB_BULK_CID:0437_SN:A1B2C3D4',
                                            'serial': 'A1B2C3D4',
                                            'location': '01110000'})
        with self.assertRaisesRegex(module.UsbError, 'serial'):
            module.target_from_record({'cid': '0437'})
        with self.assertRaisesRegex(module.UsbError, 'CID'):
            module.target_from_record({'serial': 'A1B2C3D4'})


class LocationTests(unittest.TestCase):
    def test_macos_location_enrichment_is_optional(self):
        self.assertEqual(load('usb_devices').ioreg_targets('win32'),
                         {'ordinary': [], 'edl': []})

    def test_ioreg_lines_are_parsed_for_both_modes(self):
        rows = [
            '  +-o QUSB_BULK_CID:0437_SN:A1B2C3D4@01110000  <class IOUSBHostDevice>',
            '  +-o OsmoAction5pro_SN:A1B2C3D4@01240000  <class IOUSBHostDevice>',
        ]
        with mock.patch.object(usb_devices.subprocess, 'check_output',
                               return_value='\n'.join(rows)):
            parsed = load('usb_devices').ioreg_targets('darwin')
        self.assertEqual(parsed['edl'],
                         [{'cid': '0437', 'serial': 'A1B2C3D4', 'location': '01110000'}])
        self.assertEqual(parsed['ordinary'],
                         [{'serial': 'A1B2C3D4', 'location': '01240000'}])

    def test_discover_with_location_merges_by_serial(self):
        module = load('usb_devices')
        inventory = support.make_inventory('edl', edl=[{'serial': 'A1B2C3D4', 'cid': '0437'}])
        extra = {'edl': [{'cid': '0437', 'serial': 'A1B2C3D4', 'location': '01110000'}],
                 'ordinary': []}
        with (mock.patch.object(module, 'discover', return_value=inventory),
              mock.patch.object(module, 'ioreg_targets', return_value=extra)):
            merged = module.discover_with_location('darwin')
        self.assertEqual(merged['edl'][0]['location'], '01110000')
        self.assertEqual(merged['location_source'], 'ioreg')


class PrivacyTests(unittest.TestCase):
    """The migrated modules must not carry the old machine's private identifiers."""

    FORBIDDEN = ('0799' + 'FF23', 'action_' + 'reverse', 'notes/' + 'evidence',
                 'backup_' + '9008', 'DEFAULT_' + 'RESTORE_SESSION', 'session-' + '03',
                 'open_' + 'tool')

    def test_no_private_identifiers_in_prep_sources(self):
        files = sorted(PREP.glob('*.py')) + [PREP / 'README.md']
        self.assertTrue(files)
        for path in files:
            text = path.read_text()
            for literal in self.FORBIDDEN:
                if literal in text:
                    self.fail('%s leaks %r' % (path.name, literal))

    def test_no_bundled_binaries_or_backups(self):
        entries = [path for path in PREP.iterdir()
                   if path.is_file() or (path.is_dir() and path.name != '__pycache__')]
        for path in entries:
            if path.name == 'manifests':
                self.assertTrue(path.is_dir())
                self.assertFalse(path.is_symlink())
                contents = list(path.iterdir())
                self.assertEqual([item.name for item in contents],
                                 ['self-built-engineering-2026-12-01.json'])
                self.assertFalse(contents[0].is_symlink())
                self.assertIsInstance(json.loads(contents[0].read_text()), dict)
                continue
            if path.name == 'abl':
                # Vendored offline ABL parser/patcher plus its identity spec.
                # Source and JSON metadata only: no image, loader or backup.
                self.assertTrue(path.is_dir())
                self.assertFalse(path.is_symlink())
                for item in sorted(path.rglob('*')):
                    if '__pycache__' in item.parts:
                        continue
                    self.assertFalse(item.is_symlink(), str(item))
                    if item.is_dir():
                        continue
                    self.assertIn(item.suffix, {'.py', '.json'},
                                  'unexpected abl payload: ' + str(item))
                    if item.suffix == '.json':
                        self.assertIsInstance(json.loads(item.read_text()), dict)
                self.assertEqual(
                    sorted(item.name for item in (path / 'specs').iterdir()),
                    ['cand_c_w22_minimal.json'])
                continue
            self.assertIn(path.suffix, {'.py', '.md'}, 'unexpected prep payload: ' + path.name)
            self.assertFalse(path.is_symlink())


if __name__ == '__main__':
    unittest.main()
