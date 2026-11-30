"""Offline contracts for the fixed self-built ABL route and D1 generation."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import prep_support as support
from prep_support import DEVINFO_FIRST, PROFILE, SECTOR, edl
import images
import routes


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RootRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='a5-root-route-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.abl = b'C' * (SECTOR * 256)
        self.loader = b'L' * 4096
        self.manifest = copy.deepcopy(routes.SELF_BUILT_MANIFEST)
        self.manifest['materials']['abl'].update(sha256=sha(self.abl), bytes=len(self.abl))
        self.manifest['materials']['loader'].update(sha256=sha(self.loader), bytes=len(self.loader))
        self.images = self.root / 'materials'
        self.images.mkdir()
        (self.images / 'self-built-abl-2026-11-30.img').write_bytes(self.abl)
        (self.images / 'RedMagicCommon_8Gen2_devprg').write_bytes(self.loader)

    def route_materials(self):
        return images.verify(self.images, route=routes.SELF_BUILT_ROUTE)

    def locked_devinfo(self):
        value = bytearray(SECTOR)
        value[:13] = b'ANDROID-BOOT!'
        return bytes(value)

    def start(self, device):
        return lambda _loader, target: support.session_for(device, target)

    def test_route_is_fixed_and_needs_only_candidate_and_loader(self):
        with patch.object(routes, 'SELF_BUILT_MANIFEST', self.manifest):
            status = images.status(self.images, route=routes.SELF_BUILT_ROUTE, profile=PROFILE)
            self.assertTrue(status['ready'])
            self.assertEqual(status['required'], ['RedMagicCommon_8Gen2_devprg',
                                                   'self-built-abl-2026-11-30.img'])
            self.assertEqual(status['devinfo_generation'], 'target-backup-minimal-unlock')
            self.assertEqual(status['route'], routes.SELF_BUILT_ROUTE)
            self.assertEqual(self.route_materials().receipt()['devinfo_mode'], 'minimal-unlock')
            with self.assertRaisesRegex(images.MaterialError, 'manifest override'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE, manifest={})
            with self.assertRaisesRegex(images.MaterialError, 'userdata'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE, include_userdata=True)
            (self.images / 'self-built-abl-2026-11-30.img').write_bytes(b'X' * len(self.abl))
            mismatched = images.status(self.images, route=routes.SELF_BUILT_ROUTE)
            self.assertIn('self-built-abl-2026-11-30.img', mismatched['mismatched'])
            (self.images / 'self-built-abl-2026-11-30.img').unlink()
            missing = images.status(self.images, route=routes.SELF_BUILT_ROUTE)
            self.assertIn('self-built-abl-2026-11-30.img', missing['missing'])
            with self.assertRaisesRegex(images.MaterialError, 'missing'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE)

    def test_d1_changes_exactly_two_bytes_and_records_hashes(self):
        with patch.object(routes, 'SELF_BUILT_MANIFEST', self.manifest):
            original = self.locked_devinfo()
            device = support.VirtualDevice(devinfo=original)
            output = self.root / 'session'
            receipt = edl.run_unlock(self.route_materials(), output, support.make_target(),
                                     profile=PROFILE, start=self.start(device))
        changed = [index for index, pair in enumerate(zip(original, device.partitions[(4, DEVINFO_FIRST)]))
                   if pair[0] != pair[1]]
        self.assertEqual(changed, [0x10, 0x18])
        self.assertTrue(receipt['devinfo_generated'])
        self.assertEqual(receipt['devinfo_status'], 'generated')
        self.assertEqual(receipt['devinfo_before_sha256'], sha(original))
        self.assertEqual(receipt['abl_sha256'], sha(self.abl))

    def test_already_unlocked_skips_devinfo_program_and_invalid_values_stop_pre_program(self):
        with patch.object(routes, 'SELF_BUILT_MANIFEST', self.manifest):
            unlocked = bytearray(self.locked_devinfo())
            unlocked[0x10] = unlocked[0x18] = 1
            device = support.VirtualDevice(devinfo=bytes(unlocked))
            receipt = edl.run_unlock(self.route_materials(), self.root / 'unlocked', support.make_target(),
                                     profile=PROFILE, start=self.start(device))
            self.assertEqual(receipt['devinfo_status'], 'already-unlocked')
            self.assertNotIn('devinfo', receipt['writes'])
            self.assertNotIn('devinfo.bin', [row[0] for row in device.writes])
            for invalid in (b'X' * SECTOR,):
                bad = support.VirtualDevice(devinfo=invalid)
                with self.assertRaises(edl.EdlError):
                    edl.run_unlock(self.route_materials(), self.root / ('bad-' + str(len(invalid))),
                                   support.make_target(), profile=PROFILE, start=self.start(bad))
                self.assertEqual(bad.writes, [])
            with self.assertRaisesRegex(edl.EdlError, 'exactly 4096'):
                edl._minimal_unlock_devinfo(self.locked_devinfo()[:100], self.root, {})
            mixed = bytearray(self.locked_devinfo())
            mixed[0x10] = 1
            bad = support.VirtualDevice(devinfo=bytes(mixed))
            with self.assertRaisesRegex(edl.EdlError, 'both be 0 or both be 1'):
                edl.run_unlock(self.route_materials(), self.root / 'mixed', support.make_target(),
                               profile=PROFILE, start=self.start(bad))
            self.assertEqual(bad.writes, [])

    def test_later_partial_abl_failure_restores_devinfo_and_abl(self):
        class PartialAbl(support.VirtualDevice):
            def cmd_program(self, lun, first, count, filename):
                if Path(filename).name == 'self-built-abl-2026-11-30.img':
                    self.partitions[(lun, first)] = b'broken' + bytes(SECTOR * count - 6)
                    raise RuntimeError('partial ABL write')
                return super().cmd_program(lun, first, count, filename)

        with patch.object(routes, 'SELF_BUILT_MANIFEST', self.manifest):
            original = self.locked_devinfo()
            device = PartialAbl(devinfo=original)
            with self.assertRaisesRegex(RuntimeError, 'partial ABL write'):
                edl.run_unlock(self.route_materials(), self.root / 'rollback', support.make_target(),
                               profile=PROFILE, start=self.start(device))
        self.assertEqual(device.partitions[(4, DEVINFO_FIRST)], original)
        receipt = json.loads((self.root / 'rollback/receipt.json').read_text())
        self.assertIn('devinfo_rollback', receipt['writes'])
        self.assertFalse(receipt.get('rollback_errors'))


if __name__ == '__main__':
    unittest.main()
