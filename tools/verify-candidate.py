#!/usr/bin/env python3
"""Verify a local release with an explicitly trusted public key and recursive inventory."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import plistlib
import sys
import subprocess

from audit_candidate import scan

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('candidate',type=Path)
parser.add_argument('--public-key',type=Path,required=True)
args=parser.parse_args()
base=args.candidate.resolve(strict=True)
subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(base/'release.json'),
                str(args.public_key),str(base/'release.json.sig')],check=True)
release=json.loads((base/'release.json').read_bytes())
if release.get('channel')!='local-candidate' or release.get('schema')!=1:
    raise SystemExit('Unsupported release manifest')
members=release['artifacts']
actual={p.name for p in base.iterdir() if p.is_file()}
if actual != set(members)|{'release.json','release.json.sig'}:
    raise SystemExit('Unexpected or missing candidate top-level artifact')
def top(name):
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name):
        raise ValueError('invalid release artifact name')
    path=base/name
    if path.is_symlink() or not path.is_file():raise ValueError('indirect release artifact')
    return path
for name,pin in members.items():
    data=top(name).read_bytes()
    if len(data)!=pin['bytes'] or hashlib.sha256(data).hexdigest()!=pin['sha256']:
        raise SystemExit('Candidate checksum differs: '+name)
    if name.endswith('.tar.gz'):
        subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(top(name)),
                        str(args.public_key),str(top(name+'.sig'))],check=True)
allowed=json.loads(top('component-inventory.json').read_bytes())
entries=0
for name in members:
    if name.endswith('.dmg') and sys.platform=='darwin':
        raw=subprocess.check_output(['hdiutil','attach','-readonly','-nobrowse','-plist',str(top(name))])
        entities=plistlib.loads(raw)['system-entities']
        mounted=[Path(e['mount-point']) for e in entities if 'mount-point' in e]
        if len(mounted)!=1:raise ValueError('unexpected disk image mount')
        mount=mounted[0]
        try:
            for file in mount.rglob('*'):
                if file.is_symlink():
                    if file==mount/'Applications' and file.readlink()==Path('/Applications'):continue
                    raise ValueError('unexpected disk image link')
                if file.is_file():entries+=len(scan(file,set(allowed)))
        finally:
            subprocess.run(['hdiutil','detach','-quiet',str(mount)],check=True)
    if name.endswith(('.zip','.tar.gz')):
        entries+=len(scan(top(name),set(allowed)))
print(json.dumps({'signature':'verified','artifacts':len(members),'expanded_entries':entries,
                  'camera_elf_count':len(allowed),'resources':'excluded'},sort_keys=True))
