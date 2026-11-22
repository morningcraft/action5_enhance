#!/usr/bin/env python3
"""Negative acceptance checks for a signed local candidate and its archive boundaries."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from audit_candidate import scan

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('candidate',type=Path)
parser.add_argument('--public-key',type=Path,required=True,
                    help='independently trusted candidate signing key; never inferred from the candidate')
args=parser.parse_args()
candidate=args.candidate.resolve(strict=True)
verify=[sys.executable,'-B',str(ROOT/'tools/verify-candidate.py')]
with tempfile.TemporaryDirectory(prefix='a5-release-rejections-') as folder:
    temporary=Path(folder)
    copy=temporary/'candidate'
    shutil.copytree(candidate,copy)
    good_key=args.public_key.resolve(strict=True)
    def rejected(arguments,fragment):
        outcome=subprocess.run(arguments,capture_output=True,text=True,timeout=12)
        if outcome.returncode==0 or fragment not in outcome.stdout+outcome.stderr:
            raise AssertionError((arguments,outcome.stdout,outcome.stderr))
    other=temporary/'other-public.pem'
    subprocess.run(['node','-e',
     "const c=require('node:crypto'),f=require('node:fs');const k=c.generateKeyPairSync('ed25519');"
     "f.writeFileSync(process.argv[1],k.publicKey.export({type:'spki',format:'pem'}));",
     str(other)],check=True)
    rejected([*verify,str(copy),'--public-key',str(other)],'signature verification failed')
    release=copy/'release.json'; backup=release.read_bytes()
    release.write_bytes(backup+b' ')
    rejected([*verify,str(copy),'--public-key',str(good_key)],'signature verification failed')
    release.write_bytes(backup)
    file=next(copy.glob('a5-photo-enhance-*.tar.gz')); data=file.read_bytes()
    file.write_bytes(data+b'X')
    rejected([*verify,str(copy),'--public-key',str(good_key)],'Candidate checksum differs')
    file.write_bytes(data)
    # Trusting a valid manifest still requires checking the content of nested archives.
    injected=temporary/'injected.zip'
    for name,content,phrase in (
       ('assets/hidden.cube',b'example','excluded resource'),
       ('../outside.py',b'test','excluded resource'),
       ('hidden.txt',b'/'+b'Users/example/private','private content'),
       ('unexpected.so',b'\x7fELFunknown payload','unregistered ELF')):
        with zipfile.ZipFile(injected,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(name,content)
        try:scan(injected,set())
        except ValueError as error:
            if phrase not in str(error):raise
        else:raise AssertionError('injected content was accepted')

    host=temporary/'host'
    with zipfile.ZipFile(next(candidate.glob('Action5-Workbench-*-macOS.zip'))) as archive:
        archive.extractall(host)
    base=host/'Action5-Workbench'
    default_sig=next((base/'dist/workbench-acceptance').glob('a5-foundation-*.sig'))
    default_sig.write_bytes(bytes(64))
    rejected(['node',str(base/'workbench/local-server.mjs'),'--fixture',str(temporary/'unused'),
              '--imports',str(temporary/'imports')],'Default package digest or signature differs')
print(json.dumps({'negative_checks':8,'rejections':['wrong release key','modified release manifest',
 'modified camera package','nested CUBE','traversal member','private path','unknown ELF',
 'tampered default package signature']},sort_keys=True))
