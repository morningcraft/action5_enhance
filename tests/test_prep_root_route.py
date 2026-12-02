"""Offline contracts for the fixed self-built route: D1 plus in-session ABL derivation.

The route no longer takes a candidate ABL from the user.  After the EDL session
twice-reads both ABL slots, the candidate is derived from the verified stock
``abl_a`` backup and only then written.  A derivation failure must happen before
any program command.
"""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import prep_support as support
from prep_support import ABL_A_FIRST, ABL_B_FIRST, DEVINFO_FIRST, PROFILE, SECTOR, edl
import abl_derive
import images
import routes

STOCK_FIXTURE = support.REPO / 'dist/android/cp3-edl-read-20261201-172430/abl_a.bin'
NEEDS_STOCK = unittest.skipUnless(STOCK_FIXTURE.is_file(),
                                 'local stock ABL fixture is not available')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stock_bytes():
    data = STOCK_FIXTURE.read_bytes()
    if sha(data) != abl_derive.STOCK_ABL_SHA256:
        raise unittest.SkipTest('local stock ABL fixture differs from the pinned baseline')
    return data


def locked_devinfo():
    value = bytearray(SECTOR)
    value[:13] = b'ANDROID-BOOT!'
    return bytes(value)


def synthetic_derivation(stock):
    """A structurally valid derivation record for tests that do not need stock bytes."""
    candidate = b'C' * (SECTOR * 256)
    return {
        'image': candidate,
        'source_sha256': sha(stock),
        'stock_payload_sha256': '0' * 64,
        'payload_sha256': abl_derive.DERIVED_PAYLOAD_SHA256,
        'derived_sha256': sha(candidate),
        'derived_bytes': len(candidate),
        'payload_bytes': abl_derive.DERIVED_PAYLOAD_BYTES,
        'compression': {'mode': 'offline-test', 'lzma_stream_size': 0, 'delta': 0},
        'auth': {'mode': 'offline-test', 'hash_updated': True,
                 'hash_entries_updated': [0], 'sha384_ph1': '0' * 96,
                 'previous_sha384_ph1': None, 'signature_valid': False,
                 'signature_note': 'offline test'},
        'patches': [
            {'index': 0, 'offset': 0, 'size': 4, 'locator': 'fixture',
             'old_hex': '00000000', 'new_hex': '01000000', 'comment': 'fixture'},
            {'index': 1, 'offset': 4, 'size': 4, 'locator': 'fixture',
             'old_hex': '00000000', 'new_hex': '01000000', 'comment': 'fixture'},
        ],
        'checks': {'size_1mib': True},
        'matches_reference_candidate': False,
        'spec': 'offline-test',
    }


class RootRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='a5-root-route-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.loader = b'L' * 4096
        self.manifest = copy.deepcopy(routes.SELF_BUILT_MANIFEST)
        self.manifest['materials']['loader'].update(sha256=sha(self.loader),
                                                    bytes=len(self.loader))
        self.images = self.root / 'materials'
        self.images.mkdir()
        (self.images / 'RedMagicCommon_8Gen2_devprg').write_bytes(self.loader)

    def route_materials(self):
        return images.verify(self.images, route=routes.SELF_BUILT_ROUTE)

    def start(self, device):
        return lambda _loader, target: support.session_for(device, target)

    def unlock(self, device, name, **overrides):
        with patch.object(routes, 'SELF_BUILT_MANIFEST', self.manifest):
            return edl.run_unlock(self.route_materials(), self.root / name,
                                  support.make_target(), profile=PROFILE,
                                  start=self.start(device), **overrides)

    def test_route_needs_only_the_loader(self):
        # A leftover candidate file from older builds is ignored: it is not part
        # of the route, not requested, and not hashed.
        stale = self.images / 'self-built-abl-2026-11-30.img'
        stale.write_bytes(b'C' * (SECTOR * 256))
        with patch.object(routes, 'SELF_BUILT_MANIFEST', self.manifest):
            status = images.status(self.images, route=routes.SELF_BUILT_ROUTE,
                                   profile=PROFILE)
            self.assertTrue(status['ready'])
            self.assertTrue(status['ready_for_default'])
            self.assertFalse(status['ready_for_full'])
            self.assertEqual(status['required'], ['RedMagicCommon_8Gen2_devprg'])
            self.assertEqual(status['missing'], [])
            self.assertEqual(status['mismatched'], [])
            self.assertEqual(sorted(status['hashes']), ['RedMagicCommon_8Gen2_devprg'])
            self.assertEqual(status['route'], routes.SELF_BUILT_ROUTE)
            self.assertEqual(status['devinfo_generation'], 'target-backup-minimal-unlock')
            materials = self.route_materials()
            self.assertEqual(materials.names, ['RedMagicCommon_8Gen2_devprg'])
            self.assertEqual(materials.receipt()['devinfo_mode'], 'minimal-unlock')
            self.assertEqual(sorted(materials.receipt()['items']),
                             ['RedMagicCommon_8Gen2_devprg'])
            with self.assertRaisesRegex(images.MaterialError, 'manifest override'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE, manifest={})
            with self.assertRaisesRegex(images.MaterialError, 'userdata'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE,
                              include_userdata=True)
            stale.write_bytes(b'X' * len(b'C' * (SECTOR * 256)))
            self.assertTrue(images.status(self.images, route=routes.SELF_BUILT_ROUTE)['ready'],
                            'a stale ABL file must not affect readiness')
            loader = self.images / 'RedMagicCommon_8Gen2_devprg'
            loader.write_bytes(b'L' * 4095)
            mismatched = images.status(self.images, route=routes.SELF_BUILT_ROUTE)
            self.assertIn('RedMagicCommon_8Gen2_devprg', mismatched['mismatched'])
            with self.assertRaisesRegex(images.MaterialError, 'sha256 mismatch'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE)
            loader.unlink()
            missing = images.status(self.images, route=routes.SELF_BUILT_ROUTE)
            self.assertIn('RedMagicCommon_8Gen2_devprg', missing['missing'])
            self.assertTrue(missing['error'])
            with self.assertRaisesRegex(images.MaterialError, 'missing'):
                images.verify(self.images, route=routes.SELF_BUILT_ROUTE)

    def test_unsupported_stock_aborts_before_any_program(self):
        device = support.VirtualDevice()  # synthetic non-stock slots
        with self.assertRaisesRegex(edl.EdlError, 'ABL 不是本路线支持的 stock 基线'):
            self.unlock(device, 'bad-stock')
        self.assertEqual(device.writes, [], 'no program command may run for an unsupported stock')
        self.assertEqual(device.resets, 0)
        receipt = json.loads((self.root / 'bad-stock/receipt.json').read_text())
        self.assertFalse(receipt['ok'])
        self.assertIn('ABL 不是本路线支持的 stock 基线', receipt['error'])
        self.assertEqual(receipt['abl_attempts'], [])
        self.assertNotIn('abl_derived', receipt)
        self.assertFalse((self.root / 'bad-stock/abl-derived.img').exists())
        self.assertEqual(receipt['abl_hashes']['abl_a'], sha(b'A' * (SECTOR * 256)))

    @NEEDS_STOCK
    def test_derived_candidate_is_written_to_both_slots_and_recorded(self):
        stock = stock_bytes()
        device = support.VirtualDevice(abl_a=stock, abl_b=stock,
                                       devinfo=locked_devinfo())
        receipt = self.unlock(device, 'derived')
        self.assertTrue(receipt['ok'])
        derived = receipt['abl_derived']
        self.assertEqual(derived['source_sha256'], abl_derive.STOCK_ABL_SHA256)
        self.assertEqual(derived['payload_sha256'], abl_derive.DERIVED_PAYLOAD_SHA256)
        self.assertEqual(receipt['abl_sha256'], derived['derived_sha256'])
        self.assertEqual(receipt['abl_hashes'],
                         {'abl_a': abl_derive.STOCK_ABL_SHA256,
                          'abl_b': abl_derive.STOCK_ABL_SHA256})
        self.assertEqual(len(derived['patches']), 2)
        self.assertEqual([item['offset'] for item in derived['patches']],
                         [304796, 304812])
        self.assertEqual([item['new_hex'] for item in derived['patches']],
                         ['36008052', '1f2003d5'])
        self.assertEqual(derived['compression']['mode'], 'liblzma-recompress')
        self.assertTrue(derived['auth']['hash_updated'])
        session = self.root / 'derived'
        image = (session / 'abl-derived.img').read_bytes()
        self.assertEqual(len(image), 1048576)
        self.assertEqual(sha(image), derived['derived_sha256'])
        self.assertEqual(image, device.partitions[(4, ABL_A_FIRST)])
        self.assertEqual(image, device.partitions[(4, ABL_B_FIRST)])
        self.assertEqual([row[0] for row in device.writes],
                         ['abl_b.bin', 'devinfo-minimal-unlocked.bin',
                          'abl-derived.img', 'abl-derived.img'])
        for slot in ('abl_a', 'abl_b'):
            self.assertEqual(receipt['writes'][slot]['sha256'], derived['derived_sha256'])
        changed = [index for index, pair in enumerate(
            zip(locked_devinfo(), device.partitions[(4, DEVINFO_FIRST)]))
            if pair[0] != pair[1]]
        self.assertEqual(changed, [0x10, 0x18])
        self.assertTrue(receipt['devinfo_generated'])
        self.assertEqual(receipt['devinfo_status'], 'generated')
        receipt_json = json.loads((session / 'receipt.json').read_text())
        self.assertEqual(receipt_json['abl_derived']['derived_sha256'],
                         derived['derived_sha256'])

    def test_already_unlocked_skips_devinfo_program_and_invalid_values_stop_pre_program(self):
        unlocked = bytearray(locked_devinfo())
        unlocked[0x10] = unlocked[0x18] = 1
        with patch.object(edl, 'derive_abl', side_effect=synthetic_derivation):
            device = support.VirtualDevice(devinfo=bytes(unlocked))
            receipt = self.unlock(device, 'unlocked')
            self.assertEqual(receipt['devinfo_status'], 'already-unlocked')
            self.assertNotIn('devinfo', receipt['writes'])
            self.assertNotIn('devinfo.bin', [row[0] for row in device.writes])
            self.assertEqual([row[0] for row in device.writes],
                             ['abl_b.bin', 'abl-derived.img', 'abl-derived.img'])
            for invalid in (b'X' * SECTOR,):
                bad = support.VirtualDevice(devinfo=invalid)
                with self.assertRaises(edl.EdlError):
                    self.unlock(bad, 'bad-' + str(len(invalid)))
                self.assertEqual(bad.writes, [])
            with self.assertRaisesRegex(edl.EdlError, 'exactly 4096'):
                edl._minimal_unlock_devinfo(locked_devinfo()[:100], self.root, {})
            mixed = bytearray(locked_devinfo())
            mixed[0x10] = 1
            bad = support.VirtualDevice(devinfo=bytes(mixed))
            with self.assertRaisesRegex(edl.EdlError, 'both be 0 or both be 1'):
                self.unlock(bad, 'mixed')
            self.assertEqual(bad.writes, [])

    @NEEDS_STOCK
    def test_later_partial_abl_failure_restores_devinfo_and_abl(self):
        stock = stock_bytes()

        class PartialAbl(support.VirtualDevice):
            def cmd_program(self, lun, first, count, filename):
                if Path(filename).name == 'abl-derived.img':
                    self.partitions[(lun, first)] = b'broken' + bytes(SECTOR * count - 6)
                    raise RuntimeError('partial ABL write')
                return super().cmd_program(lun, first, count, filename)

        device = PartialAbl(abl_a=stock, abl_b=stock, devinfo=locked_devinfo())
        with self.assertRaisesRegex(RuntimeError, 'partial ABL write'):
            self.unlock(device, 'rollback')
        self.assertEqual(device.partitions[(4, DEVINFO_FIRST)], locked_devinfo())
        self.assertEqual(device.partitions[(4, ABL_A_FIRST)], stock)
        self.assertEqual(device.partitions[(4, ABL_B_FIRST)], stock)
        receipt = json.loads((self.root / 'rollback/receipt.json').read_text())
        self.assertIn('devinfo_rollback', receipt['writes'])
        self.assertIn('abl_a_rollback', receipt['writes'])
        self.assertFalse(receipt.get('rollback_errors'))


if __name__ == '__main__':
    unittest.main()
