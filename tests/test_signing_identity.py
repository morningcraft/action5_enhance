"""Persistent identity custody and reuse; no private key data in test output."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('signing_identity',ROOT/'tools/signing_identity.py');identity=importlib.util.module_from_spec(spec);spec.loader.exec_module(identity)

class SigningIdentityTests(unittest.TestCase):
    def test_new_identity_is_private_persistent_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp).resolve()/'project-signing';first=identity.create(directory)
            key=(directory/'release-private.pem').read_bytes()
            self.assertEqual(directory.stat().st_mode&0o777,0o700)
            self.assertEqual((directory/'release-private.pem').stat().st_mode&0o777,0o600)
            self.assertEqual(identity.inspect(directory)['identity'],first['identity'])
            with self.assertRaisesRegex(ValueError,'already exists'):identity.create(directory)
            self.assertEqual((directory/'release-private.pem').read_bytes(),key)
            (directory/'release-private.pem').chmod(0o644)
            with self.assertRaisesRegex(ValueError,'permissions'):identity.inspect(directory)
    def test_descriptor_rejects_unknown_and_duplicate_json_fields(self):
        import json
        doc={'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release','key_id':'a'*16,'public_key_spki_sha256':'a'*64}
        for name in ('private_key_pem','private_key_path','comment'):
            invalid={**doc,name:'not-public'}
            with self.assertRaises(ValueError):identity.validate_descriptor(json.dumps(invalid))
        repeated=json.dumps(doc)[:-1]+',"schema":1}'
        with self.assertRaisesRegex(ValueError,'duplicate'):identity.validate_descriptor(repeated)

    def test_repository_and_indirect_storage_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'outside'):identity.safe_directory(ROOT/'private-signing')
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);(folder/'real').mkdir();(folder/'link').symlink_to(folder/'real')
            with self.assertRaisesRegex(ValueError,'indirect'):identity.safe_directory(folder/'link')
