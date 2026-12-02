"""Audit archive boundaries and the registered daily ELF inventory."""
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from test_lifecycle import REPO, DIST
import sys
sys.path.insert(0,str(REPO/'tools'))
from audit_candidate import known_elf, scan


class ReleaseAuditTests(unittest.TestCase):
    def test_binary_components_and_nested_lut_rejection(self):
        elf=known_elf(DIST)
        self.assertEqual(len(elf),8)
        self.assertEqual(sum(row['static'] for row in elf.values()),1)
        self.assertTrue(all(row['machine']==183 for row in elf.values()))
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            inner=io.BytesIO()
            with zipfile.ZipFile(inner,'w') as z:z.writestr('concealed.a5lt',b'resource')
            outer=root/'review.zip'
            with zipfile.ZipFile(outer,'w') as z:z.writestr('nested.zip',inner.getvalue())
            with self.assertRaisesRegex(ValueError,'excluded resource'):
                scan(outer,set(elf))
