"""Offline tests for foundation/prep/images.py (material location and SHA-256 pinning)."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import prep_support as support
from prep_support import images, MATERIAL_NAMES, SECTOR, sha


class DefaultManifestTests(unittest.TestCase):
    def test_default_manifest_pins_four_materials_without_payload(self):
        manifest = images.load_manifest()
        self.assertEqual(sorted(manifest['materials']), sorted(MATERIAL_NAMES))
        partitions = sorted(item['partition'] or 'loader'
                            for item in manifest['materials'].values())
        self.assertEqual(partitions, ['abl', 'devinfo', 'loader', 'userdata'])
        for name, item in manifest['materials'].items():
            self.assertRegex(item['sha256'], r'^[0-9a-f]{64}$', name)
            self.assertGreater(item['bytes'], 0)
        self.assertEqual(manifest['model'], 'qcs8550_ac204')

    def test_no_material_payload_is_embedded(self):
        # The manifest may only carry identity metadata.
        for item in images.DEFAULT_MANIFEST['materials'].values():
            self.assertEqual(set(item) - {'sha256', 'bytes', 'partition', 'sectors'}, set())


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-materials-')
        self.addCleanup(self.folder.cleanup)
        self.fixture = support.materials_fixture(Path(self.folder.name), userdata_sectors=8)

    def test_verified_materials_expose_paths_digests_and_partitions(self):
        materials = images.verify(self.fixture.directory, manifest=self.fixture.manifest, include_userdata=True)
        self.assertEqual(sorted(materials.names), sorted(MATERIAL_NAMES))
        self.assertEqual(materials.loader_path(), self.fixture.directory / MATERIAL_NAMES[-1])
        self.assertEqual(materials.sectors_for('devinfo'), 1)
        self.assertEqual(materials.sectors_for('abl'), 256)
        self.assertEqual(materials.sectors_for('userdata'), 8)
        self.assertEqual(materials.for_partition('devinfo')['sha256'],
                         sha(self.fixture.contents['devinfo_unlocked.bin']))
        receipt = materials.receipt()
        self.assertEqual(sorted(receipt['items']), sorted(MATERIAL_NAMES))
        self.assertNotIn(str(self.folder.name), json.dumps(receipt))

    def test_missing_material_is_rejected(self):
        (self.fixture.directory / 'abl-factory.img').unlink()
        with self.assertRaisesRegex(images.MaterialError, 'missing'):
            images.verify(self.fixture.directory, manifest=self.fixture.manifest)

    def test_userdata_is_optional_by_default_but_required_for_full_mode(self):
        (self.fixture.directory / 'userdata.img').unlink()
        materials = images.verify(self.fixture.directory, manifest=self.fixture.manifest)
        self.assertNotIn('userdata.img', materials.names)
        with self.assertRaisesRegex(images.MaterialError, 'missing'):
            images.verify(self.fixture.directory, manifest=self.fixture.manifest,
                          include_userdata=True)

    def test_one_flipped_byte_is_rejected(self):
        target = self.fixture.directory / 'userdata.img'
        data = bytearray(target.read_bytes())
        data[0] ^= 0xff
        target.write_bytes(bytes(data))
        with self.assertRaisesRegex(images.MaterialError, 'sha256 mismatch'):
            images.verify(self.fixture.directory, manifest=self.fixture.manifest, include_userdata=True)

    def test_truncated_material_is_rejected(self):
        target = self.fixture.directory / 'prog_ufs_firehose_sm8550.elf'
        target.write_bytes(target.read_bytes()[:-1])
        with self.assertRaisesRegex(images.MaterialError, 'sha256 mismatch'):
            images.verify(self.fixture.directory, manifest=self.fixture.manifest)

    def test_missing_directory_is_rejected(self):
        with self.assertRaisesRegex(images.MaterialError, 'not found'):
            images.verify(Path(self.folder.name) / 'absent', manifest=self.fixture.manifest)
        with self.assertRaisesRegex(images.MaterialError, 'no material directory'):
            images.verify(None, manifest=self.fixture.manifest)

    def test_profile_model_mismatch_is_rejected(self):
        with self.assertRaisesRegex(images.MaterialError, 'pinned for model'):
            images.verify(self.fixture.directory, manifest=self.fixture.manifest,
                          profile={'model': 'other_device'})


class ManifestValidationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-manifest-')
        self.addCleanup(self.folder.cleanup)
        self.fixture = support.materials_fixture(Path(self.folder.name), userdata_sectors=2)

    def manifest(self):
        return json.loads(json.dumps(self.fixture.manifest))

    def test_bad_schema_is_rejected(self):
        manifest = self.manifest()
        manifest['schema'] = 2
        with self.assertRaisesRegex(images.MaterialError, 'schema'):
            images.load_manifest(manifest=manifest)

    def test_bad_digest_is_rejected(self):
        manifest = self.manifest()
        manifest['materials']['userdata.img']['sha256'] = 'not-a-digest'
        with self.assertRaisesRegex(images.MaterialError, 'SHA-256'):
            images.load_manifest(manifest=manifest)

    def test_unknown_partition_is_rejected(self):
        manifest = self.manifest()
        manifest['materials']['devinfo_unlocked.bin']['partition'] = 'boot'
        with self.assertRaisesRegex(images.MaterialError, 'partition'):
            images.load_manifest(manifest=manifest)

    def test_size_must_match_sectors(self):
        manifest = self.manifest()
        manifest['materials']['abl-factory.img']['bytes'] = 4096
        with self.assertRaisesRegex(images.MaterialError, 'sectors x'):
            images.load_manifest(manifest=manifest)

    def test_manifest_without_loader_is_rejected(self):
        manifest = self.manifest()
        del manifest['materials']['prog_ufs_firehose_sm8550.elf']
        with self.assertRaisesRegex(images.MaterialError, 'loader'):
            images.load_manifest(manifest=manifest)

    def test_environment_override_is_used(self):
        path = Path(self.folder.name) / 'manifest.json'
        path.write_text(json.dumps(self.fixture.manifest))
        with mock.patch.dict(os.environ, {images.MANIFEST_ENV: str(path)}):
            loaded = images.load_manifest()
        self.assertEqual(sorted(loaded['materials']), sorted(self.fixture.manifest['materials']))


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-status-')
        self.addCleanup(self.folder.cleanup)
        self.fixture = support.materials_fixture(Path(self.folder.name), userdata_sectors=2)

    def test_ready_directory_reports_hashes(self):
        payload = images.status(self.fixture.directory, manifest=self.fixture.manifest)
        self.assertTrue(payload['ready'])
        self.assertEqual(payload['missing'], [])
        self.assertEqual(sorted(payload['hashes']), sorted(MATERIAL_NAMES))
        self.assertIsNone(payload['error'])

    def test_incomplete_directory_reports_missing_without_raising(self):
        (self.fixture.directory / 'userdata.img').unlink()
        payload = images.status(self.fixture.directory, manifest=self.fixture.manifest)
        self.assertTrue(payload['ready'])
        self.assertTrue(payload['ready_for_default'])
        self.assertFalse(payload['ready_for_full'])
        self.assertEqual(payload['missing'], ['userdata.img'])
        self.assertIsNone(payload['error'])

    def test_skipped_userdata_mismatch_does_not_block_default(self):
        userdata = self.fixture.directory / 'userdata.img'
        userdata.write_bytes(b'X' * userdata.stat().st_size)
        payload = images.status(self.fixture.directory, manifest=self.fixture.manifest)
        self.assertTrue(payload['ready_for_default'])
        self.assertFalse(payload['ready_for_full'])
        self.assertIn('userdata.img', payload['mismatched'])
        self.assertNotIn('userdata.img', images.verify(self.fixture.directory,
                         manifest=self.fixture.manifest).names)
        with self.assertRaisesRegex(images.MaterialError, 'sha256 mismatch'):
            images.verify(self.fixture.directory, manifest=self.fixture.manifest,
                          include_userdata=True)

    def test_default_status_allows_manifest_without_optional_userdata(self):
        manifest = json.loads(json.dumps(self.fixture.manifest))
        del manifest['materials']['userdata.img']
        (self.fixture.directory / 'userdata.img').unlink()
        payload = images.status(self.fixture.directory, manifest=manifest)
        self.assertTrue(payload['ready_for_default'])
        self.assertFalse(payload['ready_for_full'])
        self.assertTrue(images.verify(self.fixture.directory, manifest=manifest))

    def test_absent_directory_is_reported_without_raising(self):
        payload = images.status(Path(self.folder.name) / 'absent', manifest=self.fixture.manifest)
        self.assertFalse(payload['ready'])
        self.assertEqual(sorted(payload['missing']), sorted(MATERIAL_NAMES))

    def test_broken_manifest_is_reported_without_raising(self):
        payload = images.status(self.fixture.directory, manifest={'schema': 2})
        self.assertFalse(payload['ready'])
        self.assertIn('schema', payload['error'])


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-loader-')
        self.addCleanup(self.folder.cleanup)
        self.fixture = support.materials_fixture(Path(self.folder.name), userdata_sectors=2)

    def test_loader_is_resolved_from_the_materials_directory(self):
        loader = images.resolve_loader(directory=self.fixture.directory,
                                       manifest=self.fixture.manifest)
        self.assertEqual(loader, self.fixture.directory / 'prog_ufs_firehose_sm8550.elf')

    def test_loader_can_be_given_explicitly(self):
        loader = images.resolve_loader(path=self.fixture.directory / 'prog_ufs_firehose_sm8550.elf',
                                       manifest=self.fixture.manifest)
        self.assertTrue(loader.is_file())

    def test_loader_digest_mismatch_is_rejected(self):
        (self.fixture.directory / 'prog_ufs_firehose_sm8550.elf').write_bytes(b'L' * 4095)
        with self.assertRaisesRegex(images.MaterialError, 'pinned SHA-256'):
            images.resolve_loader(directory=self.fixture.directory,
                                  manifest=self.fixture.manifest)

    def test_loader_without_a_source_is_rejected(self):
        with self.assertRaisesRegex(images.MaterialError, 'no loader'):
            images.resolve_loader(manifest=self.fixture.manifest)


if __name__ == '__main__':
    unittest.main()
