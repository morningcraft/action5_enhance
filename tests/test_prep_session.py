"""End-to-end rehearsal of the single 9008 session against a virtual device.

No hardware is touched: synthetic GPTs and partitions are served by
``prep_support.VirtualDevice`` which implements exactly the Firehose calls
``edl.run_unlock`` makes.
"""
import json
from pathlib import Path
import tempfile
import unittest

import prep_support as support
from prep_support import (ABL_A_FIRST, ABL_B_FIRST, DEVINFO_FIRST, MATERIAL_NAMES,
                          PROFILE, SECTOR, USERDATA_FIRST, edl, sha)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-session-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.fixture = support.materials_fixture(self.root / 'materials', userdata_sectors=8)
        self.materials = self.fixture.materials
        self.target = support.make_target()
        self.output = self.root / 'session'

    def start(self, device, calls=None):
        def factory(loader, target):
            if calls is not None:
                calls.append({'loader': Path(loader), 'target': target})
            return support.session_for(device, target)
        return factory

    def receipt(self):
        return json.loads((self.output / 'receipt.json').read_text())

    def test_default_session_never_touches_userdata_and_resets(self):
        # Slot A is already the factory ABL, slot B is stock: only slot B changes.
        factory = self.fixture.contents['abl-factory.img']
        device = support.VirtualDevice(abl_a=factory, abl_b=b'B' * (SECTOR * 256))
        calls = []
        receipt = edl.run_unlock(self.materials, self.output, self.target,
                                 profile=PROFILE, start=self.start(device, calls))
        self.assertTrue(receipt['ok'])
        self.assertTrue(receipt['reset_ack'])
        self.assertEqual(device.resets, 1)
        self.assertEqual(len(calls), 1, 'exactly one session may be opened')
        # Default-safe mode backs up only boot partitions, each twice.
        self.assertEqual(sorted(receipt['backup']),
                         ['abl_a.bin', 'abl_b.bin', 'devinfo.bin'])
        self.assertTrue(all(item['twice'] for item in receipt['backup'].values()))
        # Program path is proven before any real image is written.
        self.assertEqual(sorted(receipt['self_test']),
                         ['self_test_abl_b', 'self_test_devinfo'])
        # Real writes: devinfo and the differing ABL slot only.
        self.assertEqual([row[0] for row in device.writes],
                         ['devinfo.bin', 'abl_b.bin', 'devinfo_unlocked.bin', 'abl-factory.img'])
        self.assertEqual(device.partitions[(4, DEVINFO_FIRST)],
                         self.fixture.contents['devinfo_unlocked.bin'])
        self.assertEqual(device.partitions[(4, ABL_B_FIRST)], factory)
        self.assertEqual(device.partitions[(4, ABL_A_FIRST)], factory)
        self.assertEqual(device.userdata, b'U' * (SECTOR * 8))
        self.assertEqual(receipt['writes']['devinfo']['sha256'],
                         sha(self.fixture.contents['devinfo_unlocked.bin']))
        self.assertTrue(receipt['writes']['devinfo']['verified'])
        self.assertEqual(receipt['geometry']['extents']['devinfo'],
                         [4, DEVINFO_FIRST, 1])
        self.assertNotIn('userdata', receipt['geometry'])
        self.assertEqual(receipt['userdata'], {'written': False, 'reason': 'default-safe'})
        self.assertEqual(receipt['boot_verification']['status'], 'pending')
        self.assertNotIn((0, USERDATA_FIRST, 8), device.reads)
        self.assertEqual((self.output / 'receipt.json').is_file(), True)
        self.assertEqual(receipt['mode'], 'engineering-preparation')
        self.assertEqual(receipt['serial'], self.target.serial)
        self.assertEqual(receipt['profile'], PROFILE['id'])

    def test_both_abl_slots_are_written_inactive_first(self):
        device = support.VirtualDevice()
        receipt = edl.run_unlock(self.materials, self.output, self.target,
                                 profile=PROFILE, start=self.start(device))
        self.assertTrue(receipt['ok'])
        abl_writes = [row for row in device.writes if row[0] == 'abl-factory.img']
        self.assertEqual([row[2] for row in abl_writes], [ABL_A_FIRST, ABL_B_FIRST])
        self.assertEqual(list(receipt['writes']),
                         ['self_test_devinfo', 'self_test_abl_b', 'devinfo', 'abl_a', 'abl_b'])

    def test_slots_already_factory_are_not_rewritten(self):
        factory = self.fixture.contents['abl-factory.img']
        device = support.VirtualDevice(abl_a=factory, abl_b=factory)
        receipt = edl.run_unlock(self.materials, self.output, self.target,
                                 profile=PROFILE, start=self.start(device))
        self.assertTrue(receipt['ok'])
        self.assertNotIn('abl_a', receipt['writes'])
        self.assertNotIn('abl_b', receipt['writes'])
        self.assertIn('abl-unchanged', [row['stage'] for row in receipt['stages']])
        self.assertEqual([row[0] for row in device.writes if row[0] == 'abl-factory.img'], [])

    def test_opt_in_userdata_write_rolls_the_active_abl_back(self):
        factory = self.fixture.contents['abl-factory.img']
        device = support.VirtualDevice(abl_a=factory, abl_b=b'B' * (SECTOR * 256),
                                       fail_on='userdata.img')
        with self.assertRaises(RuntimeError):
            edl.run_unlock(self.materials, self.output, self.target,
                           profile=PROFILE, include_userdata=True, start=self.start(device))
        receipt = self.receipt()
        self.assertFalse(receipt['ok'])
        self.assertIn('injected program failure', receipt['error'])
        self.assertIn('abl_b_rollback', receipt['writes'])
        self.assertTrue(receipt['writes']['abl_b_rollback']['verified'])
        self.assertEqual(device.partitions[(4, ABL_B_FIRST)], b'B' * (SECTOR * 256))
        self.assertEqual(device.resets, 1)
        self.assertIn('abl-rollback-ok', [row['stage'] for row in receipt['stages']])

    def test_failed_backup_stops_before_any_write_and_keeps_the_loader(self):
        class Mismatched(support.VirtualDevice):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.devinfo_reads = 0

            def cmd_read(self, lun, first, count, filename, display=False):
                if (lun, first) == (4, DEVINFO_FIRST):
                    self.devinfo_reads += 1
                    if self.devinfo_reads == 2:
                        Path(filename).write_bytes(b'\xee' * (count * SECTOR))
                        return True
                return super().cmd_read(lun, first, count, filename, display)

        device = Mismatched()
        with self.assertRaisesRegex(edl.EdlError, 'readback mismatch'):
            edl.run_unlock(self.materials, self.output, self.target,
                           profile=PROFILE, start=self.start(device))
        receipt = self.receipt()
        self.assertFalse(receipt['ok'])
        self.assertEqual(receipt['writes'], {})
        self.assertEqual(device.writes, [])
        self.assertTrue(receipt['reset_skipped'])
        self.assertEqual(device.resets, 0)

    def test_wrong_userdata_geometry_stops_before_any_write(self):
        self.fixture = support.materials_fixture(self.root / 'other', userdata_sectors=8)
        device = support.VirtualDevice(userdata_sectors=4)
        with self.assertRaisesRegex(edl.EdlError, 'userdata geometry'):
            edl.run_unlock(self.fixture.materials, self.output, self.target,
                           profile=PROFILE, include_userdata=True, start=self.start(device))
        self.assertEqual(device.writes, [])
        self.assertEqual(device.resets, 0)

    def test_existing_output_directory_is_refused(self):
        self.output.mkdir()
        with self.assertRaisesRegex(edl.EdlError, 'already exists'):
            edl.run_unlock(self.materials, self.output, self.target,
                           profile=PROFILE, start=self.start(support.VirtualDevice()))

    def test_session_open_failure_is_recorded_without_a_reset(self):
        device = support.VirtualDevice()

        def broken_start(loader, target):
            raise edl.EdlError('sahara identity mismatch')

        with self.assertRaisesRegex(edl.EdlError, 'sahara identity mismatch'):
            edl.run_unlock(self.materials, self.output, self.target,
                           profile=PROFILE, start=broken_start)
        receipt = self.receipt()
        self.assertFalse(receipt['ok'])
        self.assertTrue(receipt['reset_skipped'])
        self.assertEqual(device.resets, 0)

    def test_changed_loader_is_rejected_before_starting_the_session(self):
        loader = self.fixture.directory / 'prog_ufs_firehose_sm8550.elf'
        loader.write_bytes(b'X' * loader.stat().st_size)
        called = []
        with self.assertRaisesRegex(edl.EdlError, 'loader changed'):
            edl.run_unlock(self.materials, self.output, self.target,
                           start=lambda *args: called.append(args))
        self.assertEqual(called, [])

    def test_no_reset_keeps_the_loader_running(self):
        device = support.VirtualDevice()
        receipt = edl.run_unlock(self.materials, self.output, self.target,
                                 profile=PROFILE, reset=False, start=self.start(device))
        self.assertTrue(receipt['ok'])
        self.assertTrue(receipt['reset_skipped'])
        self.assertEqual(device.resets, 0)

    def test_receipt_records_material_identity_but_not_absolute_sources(self):
        device = support.VirtualDevice()
        edl.run_unlock(self.materials, self.output, self.target,
                       profile=PROFILE, start=self.start(device))
        text = (self.output / 'receipt.json').read_text()
        receipt = json.loads(text)
        self.assertEqual(sorted(receipt['materials']['items']), sorted(MATERIAL_NAMES))
        self.assertNotIn(str(self.root), text)


if __name__ == '__main__':
    unittest.main()
