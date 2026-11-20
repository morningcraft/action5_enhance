"""Offline tests for foundation/prep/restore.py (stock restore from a session backup)."""
import json
from pathlib import Path
import tempfile
import unittest

import prep_support as support
from prep_support import (ABL_A_FIRST, ABL_B_FIRST, DEVINFO_FIRST, PROFILE, SECTOR,
                          USERDATA_FIRST, restore, sha)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-restore-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def factory(self):
        return b'F' * (SECTOR * 256)

    def stock_session(self, **kwargs):
        factory = self.factory()
        return support.build_prep_session(self.root / 'session', factory_sha=sha(factory),
                                          **kwargs)

    def stock_abl_a(self, content=None):
        content = content or b'S' * (SECTOR * 256)
        path = self.root / 'stock-abl-a.img'
        path.write_bytes(content)
        return path, sha(content)

    def test_plan_validates_all_sources(self):
        session = self.stock_session()
        plan = restore.load_plan(session.root)
        self.assertEqual(sorted(plan['entries']),
                         ['abl_a', 'abl_b', 'devinfo', 'userdata'])
        self.assertEqual(plan['serial'], support.DEVICE_SERIAL)
        self.assertRegex(plan['receipt_sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(plan['entries']['devinfo']['lun'], 4)
        self.assertEqual(plan['entries']['devinfo']['first'], DEVINFO_FIRST)
        self.assertEqual(plan['entries']['abl_a']['first'], ABL_A_FIRST)
        self.assertEqual(plan['entries']['abl_b']['first'], ABL_B_FIRST)
        self.assertEqual(plan['entries']['userdata']['lun'], 0)
        self.assertEqual(plan['entries']['userdata']['first'], USERDATA_FIRST)
        self.assertEqual(plan['entries']['abl_a']['sha256'], sha(session.files['abl_a.bin']))

    def test_tampered_source_is_rejected(self):
        session = self.stock_session()
        data = bytearray((session.root / 'devinfo.bin').read_bytes())
        data[0] ^= 0xFF
        (session.root / 'devinfo.bin').write_bytes(bytes(data))
        with self.assertRaisesRegex(restore.RestoreError, 'does not match'):
            restore.load_plan(session.root)

    def test_backup_that_was_not_read_twice_is_rejected(self):
        session = support.build_prep_session(self.root / 'session', twice=False)
        with self.assertRaisesRegex(restore.RestoreError, 'read twice'):
            restore.load_plan(session.root)

    def test_missing_source_is_rejected(self):
        session = self.stock_session()
        (session.root / 'abl_b.bin').unlink()
        with self.assertRaisesRegex(restore.RestoreError, 'missing rollback source'):
            restore.load_plan(session.root)

    def test_short_source_is_rejected(self):
        session = self.stock_session()
        (session.root / 'devinfo.bin').write_bytes(b'')
        with self.assertRaisesRegex(restore.RestoreError, 'does not match'):
            restore.load_plan(session.root)

    def test_not_a_preparation_session_is_rejected(self):
        session = support.build_prep_session(self.root / 'session',
                                             mode='live-read-only')
        with self.assertRaisesRegex(restore.RestoreError, 'not an engineering'):
            restore.load_plan(session.root)

    def test_missing_receipt_is_rejected(self):
        with self.assertRaisesRegex(restore.RestoreError, 'receipt not found'):
            restore.load_plan(self.root / 'absent')

    def test_malformed_receipt_records_are_rejected(self):
        session = self.stock_session()
        receipt = json.loads((session.root / 'receipt.json').read_text())
        receipt['backup'] = ['not', 'an', 'object']
        (session.root / 'receipt.json').write_text(json.dumps(receipt))
        with self.assertRaisesRegex(restore.RestoreError, 'backup record'):
            restore.load_plan(session.root)

    def test_geometry_disagreement_is_rejected(self):
        session = self.stock_session()
        receipt = json.loads((session.root / 'receipt.json').read_text())
        receipt['geometry']['extents']['devinfo'][1] += 1
        (session.root / 'receipt.json').write_text(json.dumps(receipt))
        with self.assertRaisesRegex(restore.RestoreError, 'geometry disagrees'):
            restore.load_plan(session.root)


class SlotATests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-slot-a-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.factory = b'F' * (SECTOR * 256)

    def session_with_engineering_slot_a(self):
        return support.build_prep_session(self.root / 'session', abl_a=self.factory,
                                          factory_sha=sha(self.factory))

    def test_engineering_slot_a_requires_an_explicit_original(self):
        session = self.session_with_engineering_slot_a()
        with self.assertRaisesRegex(restore.RestoreError, 'engineering ABL'):
            restore.load_plan(session.root)

    def test_old_session_without_factory_digest_requires_an_explicit_original(self):
        session = support.build_prep_session(self.root / 'session', with_geometry=False)
        with self.assertRaisesRegex(restore.RestoreError, 'engineering ABL'):
            restore.load_plan(session.root)

    def test_explicit_original_slot_a_is_accepted(self):
        session = self.session_with_engineering_slot_a()
        content = b'S' * (SECTOR * 256)
        source = self.root / 'stock-abl-a.img'
        source.write_bytes(content)
        plan = restore.load_plan(session.root, abl_a=source, abl_a_sha256=sha(content))
        self.assertEqual(plan['entries']['abl_a']['sha256'], sha(content))
        self.assertEqual(plan['entries']['abl_a']['source'], str(source.resolve()))
        self.assertEqual(plan['entries']['abl_a']['first'], ABL_A_FIRST)
        self.assertEqual(plan['entries']['abl_a']['sectors'], 256)

    def test_explicit_original_needs_a_digest(self):
        session = self.session_with_engineering_slot_a()
        source = self.root / 'stock-abl-a.img'
        source.write_bytes(b'S' * (SECTOR * 256))
        with self.assertRaisesRegex(restore.RestoreError, 'sha256'):
            restore.load_plan(session.root, abl_a=source)

    def test_explicit_original_digest_must_match(self):
        session = self.session_with_engineering_slot_a()
        source = self.root / 'stock-abl-a.img'
        source.write_bytes(b'S' * (SECTOR * 256))
        with self.assertRaisesRegex(restore.RestoreError, 'does not match the supplied'):
            restore.load_plan(session.root, abl_a=source, abl_a_sha256=sha(b'other'))

    def test_explicit_factory_image_is_rejected_as_original(self):
        session = self.session_with_engineering_slot_a()
        source = self.root / 'engineering-abl.img'
        source.write_bytes(self.factory)
        with self.assertRaisesRegex(restore.RestoreError, 'engineering ABL, not the original'):
            restore.load_plan(session.root, abl_a=source, abl_a_sha256=sha(self.factory))

    def test_session_without_userdata_backup_plans_no_userdata(self):
        session = support.build_prep_session(self.root / 'session', with_userdata=False,
                                             factory_sha=sha(self.factory))
        plan = restore.load_plan(session.root)
        self.assertNotIn('userdata', plan['entries'])


class RunRestoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-run-restore-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.factory = b'F' * (SECTOR * 256)
        self.session = support.build_prep_session(self.root / 'session', userdata_sectors=4,
                                                  factory_sha=sha(self.factory))
        self.plan = restore.load_plan(self.session.root)
        self.loader = self.root / 'prog_ufs_firehose_sm8550.elf'
        self.loader.write_bytes(b'L' * 4096)
        self.target = support.make_target()
        self.output = self.root / 'restore-session'

    def start(self, device, calls=None):
        def factory(loader, target):
            if calls is not None:
                calls.append((Path(loader), target))
            return support.session_for(device, target)
        return factory

    def test_restore_writes_every_source_and_verifies_readback(self):
        device = support.VirtualDevice(userdata_sectors=4, devinfo=b'X' * SECTOR,
                                       abl_a=b'F' * (SECTOR * 256),
                                       abl_b=b'F' * (SECTOR * 256),
                                       userdata=b'Z' * (SECTOR * 4))
        calls = []
        receipt = restore.run_restore(self.plan, self.output, self.target, self.loader,
                                      start=self.start(device, calls))
        self.assertTrue(receipt['ok'])
        self.assertTrue(receipt['reset_ack'])
        self.assertEqual(device.resets, 1)
        self.assertEqual(len(calls), 1, 'restore opens exactly one session')
        self.assertEqual(calls[0][0], self.loader)
        self.assertEqual([row[0] for row in device.writes],
                         ['devinfo.bin', 'abl_a.bin', 'abl_b.bin', 'userdata.bin'])
        self.assertEqual(device.partitions[(4, DEVINFO_FIRST)], self.session.files['devinfo.bin'])
        self.assertEqual(device.partitions[(4, ABL_A_FIRST)], self.session.files['abl_a.bin'])
        self.assertEqual(device.partitions[(4, ABL_B_FIRST)], self.session.files['abl_b.bin'])
        self.assertEqual(device.userdata, self.session.files['userdata.bin'])
        self.assertEqual(sorted(receipt['current']), ['abl_a', 'abl_b', 'devinfo'])
        self.assertTrue(all(item['verified'] for item in receipt['writes'].values()))
        self.assertEqual(receipt['mode'], 'stock-restore')
        self.assertTrue((self.output / 'receipt.json').is_file())

    def test_userdata_can_be_skipped(self):
        device = support.VirtualDevice(userdata_sectors=4)
        receipt = restore.run_restore(self.plan, self.output, self.target, self.loader,
                                      include_userdata=False, start=self.start(device))
        self.assertTrue(receipt['ok'])
        self.assertNotIn('userdata', receipt['writes'])
        self.assertEqual([row[0] for row in device.writes],
                         ['devinfo.bin', 'abl_a.bin', 'abl_b.bin'])

    def test_live_geometry_mismatch_is_refused_before_writing(self):
        plan = json.loads(json.dumps(self.plan))
        plan['entries']['devinfo']['first'] += 1
        device = support.VirtualDevice(userdata_sectors=4)
        with self.assertRaisesRegex(restore.RestoreError, 'live GPT geometry'):
            restore.run_restore(plan, self.output, self.target, self.loader,
                                start=self.start(device))
        self.assertEqual(device.writes, [])
        self.assertEqual(device.resets, 0)

    def test_failed_write_stops_and_keeps_a_readable_receipt(self):
        device = support.VirtualDevice(userdata_sectors=4, fail_on='abl_b.bin')
        with self.assertRaises(RuntimeError):
            restore.run_restore(self.plan, self.output, self.target, self.loader,
                                start=self.start(device))
        receipt = json.loads((self.output / 'receipt.json').read_text())
        self.assertFalse(receipt['ok'])
        self.assertIn('injected program failure', receipt['error'])
        self.assertIn('devinfo', receipt['writes'])
        self.assertNotIn('abl_b', receipt['writes'])
        self.assertEqual(device.resets, 1, 'a partial restore still leaves EDL')

    def test_existing_output_directory_is_refused(self):
        self.output.mkdir()
        with self.assertRaisesRegex(restore.RestoreError, 'already exists'):
            restore.run_restore(self.plan, self.output, self.target, self.loader,
                                start=self.start(support.VirtualDevice(userdata_sectors=4)))

    def test_plan_without_boot_source_is_refused(self):
        plan = dict(self.plan)
        plan['entries'] = {name: value for name, value in plan['entries'].items()
                           if name != 'abl_a'}
        with self.assertRaisesRegex(restore.RestoreError, 'missing a boot partition'):
            restore.run_restore(plan, self.output, self.target, self.loader,
                                start=self.start(support.VirtualDevice()))


if __name__ == '__main__':
    unittest.main()
