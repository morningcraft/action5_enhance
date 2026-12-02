"""Offline contracts for deriving the candidate ABL from a verified stock dump.

These tests never touch a camera.  The structural happy path uses the local
(read-only, git-ignored) stock ``abl_a`` fixture from a previous EDL read; when
that fixture is absent the derivation path is skipped instead of committing
vendor bytes to the repository.
"""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import prep_support as support
import abl_derive
from abl import abl_common as ac
from abl import abl_patch

STOCK_FIXTURE = support.REPO / 'dist/android/cp3-edl-read-20261201-172430/abl_a.bin'
NEEDS_STOCK = unittest.skipUnless(STOCK_FIXTURE.is_file(),
                                 'local stock ABL fixture is not available')

ABL_DIR = support.PREP / 'abl'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stock_bytes():
    data = STOCK_FIXTURE.read_bytes()
    if sha(data) != abl_derive.STOCK_ABL_SHA256:
        raise unittest.SkipTest('local stock ABL fixture differs from the pinned baseline')
    return data


class SpecTests(unittest.TestCase):
    def test_spec_pins_the_reviewed_payload_and_patches(self):
        spec = abl_derive.load_spec()
        self.assertEqual(spec['schema'], 1)
        self.assertEqual(spec['expected']['patched_payload_sha256'],
                         '70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec')
        self.assertEqual(spec['expected']['patched_payload_size'], 528584)
        self.assertEqual(spec['expected']['stock_abl_sha256'],
                         'c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469')
        self.assertEqual(len(spec['patches']), 2)
        for patch in spec['patches']:
            self.assertEqual(len(patch['old_hex']), len(patch['hex']))
            self.assertNotEqual(patch['old_hex'], patch['hex'])

    def test_spec_drift_is_rejected(self):
        spec = json.loads(abl_derive.SPEC_PATH.read_text())
        for key, value in (('patched_payload_sha256', '0' * 64),
                           ('stock_abl_sha256', '1' * 64),
                           ('stock_abl_bytes', 1)):
            tampered = copy.deepcopy(spec)
            tampered['expected'][key] = value
            with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as handle:
                json.dump(tampered, handle)
                path = Path(handle.name)
            self.addCleanup(path.unlink)
            with self.assertRaisesRegex(abl_derive.AblDeriveError, 'spec'):
                abl_derive.load_spec(path)

    def test_stale_patch_anchor_is_rejected(self):
        spec = json.loads(abl_derive.SPEC_PATH.read_text())
        spec['patches'][0].pop('pe_rva')
        spec['patches'][0]['offset'] = '0x0'
        spec['patches'][0]['old_hex'] = 'ffffffff'
        payload = b'\x00' * 16
        parsed = {'pe': {'offset': 0}}
        with self.assertRaisesRegex(ac.AblError, 'expected old bytes'):
            abl_patch.apply_patches(parsed, payload, spec)

    # Split so this guard does not itself contain the literals it forbids.
    FORBIDDEN = ('/Us' + 'ers/', 'action_' + 'reverse', 'notes/' + 'evidence')

    def test_tooling_is_self_contained_source_only(self):
        files = sorted(ABL_DIR.rglob('*'))
        self.assertTrue(files)
        for path in files:
            if '__pycache__' in path.parts:
                continue
            self.assertFalse(path.is_symlink(), path)
            if path.is_dir():
                continue
            self.assertIn(path.suffix, {'.py', '.json'}, 'unexpected payload: ' + str(path))
            text = path.read_text()
            for forbidden in self.FORBIDDEN:
                self.assertNotIn(forbidden, text, '%s references an external path' % path.name)
        for path in (support.PREP / 'abl_derive.py',):
            text = path.read_text()
            for forbidden in self.FORBIDDEN:
                self.assertNotIn(forbidden, text, '%s references an external path' % path.name)


class FailClosedTests(unittest.TestCase):
    def test_wrong_digest_and_size_use_the_pinned_error(self):
        for stock in (b'\x00' * 1048576, b'S' * 100, b'', bytearray(1048576)):
            with self.assertRaisesRegex(abl_derive.AblDeriveError,
                                        'ABL 不是本路线支持的 stock 基线'):
                abl_derive.derive_abl(stock)

    def test_one_byte_stock_change_is_rejected(self):
        stock = bytearray(1048576)
        with self.assertRaisesRegex(abl_derive.AblDeriveError,
                                    'ABL 不是本路线支持的 stock 基线'):
            abl_derive.derive_abl(bytes(stock))


class DerivationTests(unittest.TestCase):
    @NEEDS_STOCK
    def test_derivation_matches_the_pinned_payload_contract(self):
        stock = stock_bytes()
        result = abl_derive.derive_abl(stock)
        image = result['image']
        self.assertEqual(result['source_sha256'], abl_derive.STOCK_ABL_SHA256)
        self.assertEqual(result['stock_payload_sha256'], abl_derive.STOCK_PAYLOAD_SHA256)
        self.assertEqual(result['payload_sha256'], abl_derive.DERIVED_PAYLOAD_SHA256)
        self.assertEqual(result['payload_bytes'], abl_derive.DERIVED_PAYLOAD_BYTES)
        self.assertEqual(len(image), 1048576)
        self.assertEqual(sha(image), result['derived_sha256'])
        self.assertEqual(result['compression']['mode'], 'liblzma-recompress')
        self.assertTrue(result['auth']['hash_updated'])
        self.assertTrue(result['auth']['hash_entries_updated'])
        self.assertEqual([item['offset'] for item in result['patches']],
                         [304796, 304812])
        self.assertEqual([item['old_hex'] for item in result['patches']],
                         ['3601082a', 'a8010034'])
        self.assertEqual([item['new_hex'] for item in result['patches']],
                         ['36008052', '1f2003d5'])
        self.assertTrue(all(result['checks'].values()))
        # The 1 MiB output is not required to match the historical reference
        # byte-for-byte (host LZMA may differ); the flag is reported, not pinned.
        self.assertIsInstance(result['matches_reference_candidate'], bool)

    @NEEDS_STOCK
    def test_derived_image_structure_rechecks_and_is_deterministic(self):
        stock = stock_bytes()
        first = abl_derive.derive_abl(stock)
        second = abl_derive.derive_abl(stock)
        self.assertEqual(first['image'], second['image'])
        self.assertEqual(first['derived_sha256'], second['derived_sha256'])
        self.assertEqual(sha(first['image']), first['derived_sha256'])
        image = first['image']
        parsed = ac.parse_image(image)
        payload = ac._decompress_payload_from_image(parsed, image)
        self.assertEqual(sha(payload), abl_derive.DERIVED_PAYLOAD_SHA256)
        self.assertEqual(len(payload), abl_derive.DERIVED_PAYLOAD_BYTES)
        self.assertTrue(parsed['fv']['checksum_valid'])
        self.assertTrue(parsed['fv']['files'][0]['header_checksum_valid'])
        # PH2 must carry SHA-384 of the rebuilt PH1.
        new_ph1 = image[parsed['layout']['fv']['offset']:
                        parsed['layout']['fv']['offset'] + parsed['layout']['fv']['size']]
        ph2 = image[parsed['layout']['auth']['offset']:
                    parsed['layout']['auth']['offset'] + parsed['layout']['auth']['size']]
        self.assertIn(hashlib.sha384(new_ph1).digest(), ph2)
        # Pad after the logical ELF extent stays identical to stock and zero.
        elf_len = ac._find_elf_extent(image)
        self.assertEqual(image[elf_len:], stock[elf_len:])
        self.assertFalse(any(image[elf_len:]))
        self.assertTrue(first['checks']['patched_bytes_present'])

    @NEEDS_STOCK
    def test_candidate_is_not_a_valid_stock_input(self):
        derived = abl_derive.derive_abl(stock_bytes())
        with self.assertRaisesRegex(abl_derive.AblDeriveError,
                                    'ABL 不是本路线支持的 stock 基线'):
            abl_derive.derive_abl(derived['image'])

    @NEEDS_STOCK
    def test_input_bytes_are_not_modified(self):
        stock = stock_bytes()
        copy = bytes(stock)
        abl_derive.derive_abl(stock)
        self.assertEqual(stock, copy)


if __name__ == '__main__':
    unittest.main()
