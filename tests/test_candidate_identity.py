"""Bounded release-identity checks; no DMG, device, or candidate build required."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'tools'))
spec=importlib.util.spec_from_file_location('build_candidate',REPO/'tools/build-candidate.py')
builder=importlib.util.module_from_spec(spec); spec.loader.exec_module(builder)


class CandidateIdentityTests(unittest.TestCase):
    def keys(self, folder):
        private=folder/'private.pem'; public=folder/'public.pem'
        code="const c=require('node:crypto'),f=require('node:fs');const k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}));f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));"
        subprocess.run(['node','-e',code,str(private),str(public)],check=True)
        private.chmod(0o600)
        return private,public

    def descriptor(self, public):
        fingerprint=hashlib.sha256(builder.public_der(public)).hexdigest()
        return {'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release','public_key_spki_sha256':fingerprint,'key_id':fingerprint[:16]}

    def test_matching_release_identity_is_accepted(self):
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work).resolve(); private,public=self.keys(folder); identity=folder/'identity.json'; identity.write_text(json.dumps(self.descriptor(public)))
            doc,fingerprint=builder.formal_identity(private,public,identity)
            self.assertEqual(doc['key_id'],fingerprint[:16])

    def test_wrong_key_and_identity_mismatch_are_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work).resolve(); private,public=self.keys(folder)
            # Create the second key in a real child directory, keeping the test independent of candidate assembly.
            other_dir=folder/'other'; other_dir.mkdir(); _,other=self.keys(other_dir)
            identity=folder/'identity.json'; identity.write_text(json.dumps(self.descriptor(public)))
            with self.assertRaisesRegex(ValueError,'do not match'):
                builder.formal_identity(private,other,identity)
            bad=self.descriptor(public); bad['purpose']='review'; identity.write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError,'invalid'):
                builder.formal_identity(private,public,identity)

    def test_formal_identity_rejects_repo_private_and_extra_descriptor_fields(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work).resolve();repo=folder/'checkout';repo.mkdir();private,public=self.keys(repo)
            descriptor=folder/'identity.json';descriptor.write_text(json.dumps(self.descriptor(public)))
            with patch.object(builder,'ROOT',repo),self.assertRaisesRegex(ValueError,'outside'):
                builder.formal_identity(private,public,descriptor)
            private,public=self.keys(folder);doc=self.descriptor(public);doc['private_key_path']='forbidden-local-path';descriptor.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError,'public schema'):
                builder.formal_identity(private,public,descriptor)

    def test_private_key_is_not_a_candidate_artifact_name(self):
        # The output contract only permits public identity material; scan enforcement protects nested archives.
        source=(REPO/'tools/build-candidate.py').read_text()
        self.assertIn("write(output/'release-public.pem'",source)
        self.assertNotIn("write(output/'signing-private.pem'",source)

