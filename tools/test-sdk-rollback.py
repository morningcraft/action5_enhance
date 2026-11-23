#!/usr/bin/env python3
"""Execute the signed candidate's source in a disposable rooted-device fixture.

Only synthetic user media and an independently signed host-build of the exact
preview-marker source are executed; ARM64/real-camera acceptance stays pending.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('candidate',type=Path);p.add_argument('--public-key',type=Path,required=True);p.add_argument('--zig',required=True);args=p.parse_args()
candidate=args.candidate.resolve(strict=True)
subprocess.run([sys.executable,'-B',str(ROOT/'tools/verify-candidate.py'),str(candidate),'--public-key',str(args.public_key)],check=True)
with tempfile.TemporaryDirectory(prefix='a5-rollback-proof-',dir='/tmp') as work:
    folder=Path(work).resolve()
    source_zip=next(candidate.glob('action5-enhance-source-*.zip'))
    with zipfile.ZipFile(source_zip) as archive:archive.extractall(folder/'source')
    source=folder/'source/action5_enhance'
    with zipfile.ZipFile(next(candidate.glob('Action5-rollback-*.zip'))) as archive:archive.extractall(folder/'old')
    old=folder/'old/Action5-rollback'
    script=folder/'rehearsal.py'
    script.write_text(r'''import json,os,subprocess,sys
from pathlib import Path
source,folder,candidate,old,zig=map(Path,sys.argv[1:])
for name in ('foundation/sdk','foundation/host','foundation/runtime'):sys.path.insert(0,str(source/name))
from lifecycle import create_fixture,read_state
from native_device import NativeDevice
from packages import STATE
root=folder/'device';four=create_fixture(root);legacy=sorted(old.glob('*.tar.gz'))
four.change(install=legacy)
user={root/'data/local/a5-2x/user-selection.json':b'{"lut":"keep","zoom":1}',root/'mnt/media_rw/emulated/A5Enhance/LUT/user.cube':b'synthetic user LUT',root/'mnt/media_rw/emulated/DCIM/user.jpg':b'synthetic user media'}
for path,data in user.items():path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
legacy_state=(root/STATE).read_bytes()
release=json.loads((candidate/'release.json').read_bytes());cohort=[candidate/row['archive'] for row in release['packages']]
expected_versions={row['version'] for row in release['packages']}
four.change(install=cohort);assert set(v['version'] for v in read_state(root).values())==expected_versions
project=folder/'marker';subprocess.run(['cp','-R',str(source/'examples/example-preview-marker'),str(project)],check=True)
def tool(*argv):subprocess.run([sys.executable,'-B',str(source/'tools/a5ext'),*map(str,argv)],check=True,stdout=subprocess.DEVNULL)
tool('build',project,'--zig',zig,'--host-fixture');archive=folder/'marker.tar.gz';tool('pack',project,'--host-fixture','--output',archive)
private=folder/'test-private.pem';public=folder/'test-public.pem'
subprocess.run(['node','-e',"const c=require('crypto'),f=require('fs'),k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600});f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));",str(private),str(public)],check=True)
signature=folder/'marker.sig';tool('sign',archive,'--host-fixture','--private-key',private,'--output',signature)
policy=folder/'policy.dylib';subprocess.run([sys.executable,'-B',str(source/'tools/build-capability-runtime.py'),'--zig',str(zig),'--host','--output',str(policy)],check=True,stdout=subprocess.DEVNULL)
host=NativeDevice(root,host_fixture=True,host_policy=policy,crypto_library=os.environ.get('A5_CRYPTO_LIBRARY'),owner=os.getpid())
try:
 host.change('install','sdk-example-preview-marker',archive,signature,public)
 assert host.status()['runtime']['packages']['sdk-example-preview-marker']['loaded']
 host.change('rollback','sdk-example-preview-marker');assert host.status()['installed']=={}
 host.change('install','sdk-example-preview-marker',archive,signature,public)
 host.change('uninstall','sdk-example-preview-marker');assert host.status()['installed']=={}
 class Interrupted(BaseException):pass
 def fail(index):
  if index==2:raise Interrupted()
 try:four.change(install=legacy,after_write=fail)
 except Interrupted:pass
 else:raise AssertionError('interruption was not reached')
 assert four.recover()['phase']=='rolled-back'
 assert set(v['version'] for v in read_state(root).values())==expected_versions
 four.change(install=legacy)
 assert (root/STATE).read_bytes()==legacy_state
 assert not (root/'run/a5-2x/sdk/control.sock').exists()
 assert not (root/'run/a5-2x/sdk/adapters.enabled').exists()
 for path,data in user.items():assert path.read_bytes()==data
 print(json.dumps({'source_snapshot':'executed','upgrade':'0.4 to '+','.join(sorted(expected_versions)),'native_install':'real isolated host worker','native_package_rollback':'passed','native_uninstall':'passed','interrupted_four_downgrade_recovery':'passed','final_four_downgrade':'exact old ledger restored','user_lut_settings_media':'unchanged','camera_operations':False},sort_keys=True))
finally:host.controller.shutdown()
''')
    subprocess.run([sys.executable,'-B',str(script),str(source),str(folder),str(candidate),str(old),str(Path(args.zig).resolve())],check=True)
