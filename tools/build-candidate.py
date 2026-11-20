#!/usr/bin/env python3
"""Assemble local release candidates from explicit sources and verified camera packages."""
import argparse
import csv
import hashlib
import io
import json
import os
import plistlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from audit_candidate import known_elf, scan

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'foundation/host'))
from packages import PROFILE, load_archive

VERSION='1.0.0-rc.6'
EXCLUDE={'CURRENT_STATE.md','tools/camera_acceptance.py','tools/build-workbench-review.mjs'}
HOST_FILES=(
    'workbench/local-server.mjs','workbench/package_bridge.py','workbench/device_host.py',
    'workbench/web/app.js','workbench/web/index.html','workbench/web/style.css',
    'workbench/Start-Offline.command',
    'foundation/host/camera_lifecycle.py','foundation/host/device_services.py',
    'foundation/host/warm_reload.py','workbench/runtime/warm_launch.py',
    'foundation/host/file_transaction.py','foundation/host/lifecycle.py','foundation/host/packages.py',
    'foundation/host/workbench_device.py','foundation/runtime/profile.json',
    'foundation/prep/bridge.py','foundation/prep/edl.py','foundation/prep/images.py',
    'foundation/prep/prepare.py','foundation/prep/restore.py','foundation/prep/usb_devices.py',
    'foundation/prep/README.md',
    'tools/lifecycle.py','tools/adb_transport.py',
)
DOCUMENTS=('LICENSE','NOTICE.md','THIRD_PARTY.md','RIGHTS_REVIEW.md','REPRODUCE.md',
           'LICENSES/GPL-3.0-or-later.txt','LICENSES/CC-BY-SA-4.0.txt','REUSE.toml',
           'third_party/ZIG-LICENSE.txt','third_party/MUSL-COPYRIGHT.txt')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    if isinstance(data,str):data=data.encode()
    path.write_bytes(data)


def encode(value):
    return (json.dumps(value,sort_keys=True,ensure_ascii=False,indent=2)+'\n').encode()


def archive(root,output):
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED,compresslevel=9) as zipped:
        for path in sorted(root.rglob('*')):
            if not path.is_file():continue
            if path.is_symlink():raise ValueError('source contains indirect file')
            row=zipfile.ZipInfo(path.relative_to(root.parent).as_posix(),(2026,11,19,0,0,0))
            row.create_system=3
            row.external_attr=((0o100755 if os.access(path,os.X_OK) else 0o100644)<<16)
            row.compress_type=zipfile.ZIP_DEFLATED
            zipped.writestr(row,path.read_bytes())


def source_files():
    ledger=ROOT/'RELEASE_ALLOWLIST.csv'
    with ledger.open() as handle:
        records=list(csv.DictReader(handle))
    names=[row['file'] for row in records if row['file'] not in EXCLUDE]
    for name in names:
        path=ROOT/name
        if (path.resolve()!=path or not path.is_file() or Path(name).is_absolute()
                or '..' in Path(name).parts):
            raise ValueError('invalid source allowlist entry: '+name)
    return sorted(names)


def sign(private,source,target):
    subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(source),str(private),str(target)],check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zig',default='zig')
    parser.add_argument('--packages',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.absolute()
    if output.exists():raise ValueError('choose a new candidate output directory')
    output.mkdir(parents=True)
    baseline=json.loads((args.packages/'build.json').read_bytes())
    if baseline['profile']!=PROFILE or baseline['protocol']!=2:
        raise ValueError('unsupported build baseline')
    if baseline!=json.loads((ROOT/'release/verified-baseline.json').read_bytes()):
        raise ValueError('packages differ from the verified four-package baseline')
    if (ROOT/'.git').exists():
        source_revision = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        if subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip():
            source_revision += '-dirty'
    else:
        source_revision = (ROOT/'SOURCE_REVISION').read_text().strip()
    environment = {'node':subprocess.check_output(['node','--version'],text=True).strip(),
                   'python':sys.version.split()[0],'camera_compiler':'Zig 0.16.0',
                   'host':sys.platform}
    write(output/'BUILD_ENVIRONMENT.json',encode(environment))
    elves=known_elf(args.packages)
    write(output/'build-baseline.json',encode(baseline))
    for doc in DOCUMENTS:
        if '/' not in doc:write(output/doc,(ROOT/doc).read_bytes())

    with tempfile.TemporaryDirectory(prefix='a5-local-release-') as temporary:
        temp=Path(temporary)
        warm=temp/'liba5_warm_reload.so'
        subprocess.run([sys.executable,str(ROOT/'tools/build-warm-runtime.py'),
                        '--zig',args.zig,'--output',str(warm)],check=True)
        from elf_inventory import inventory
        elves[digest(warm)]={'package':'installer-runtime','member':warm.name,**inventory(warm.read_bytes())}
        write(output/'component-inventory.json',encode(elves))
        private=temp/'signing-private.pem'
        public=output/'release-public.pem'
        subprocess.run(['node','-e',
          "const c=require('node:crypto'),f=require('node:fs');const k=c.generateKeyPairSync('ed25519');"
          "f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600});"
          "f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));"
          "const b=k.publicKey.export({type:'spki',format:'der'});"
          "f.writeFileSync(process.argv[3],c.createHash('sha256').update(b).digest('hex')+'\\n');",
          str(private),str(public),str(output/'PUBLIC_KEY_SHA256')],check=True)
        workbench=temp/'Action5-Workbench'
        optional=temp/'Optional-capabilities'
        optional.mkdir()
        defaults={}
        bundle=workbench/'dist/workbench-acceptance'
        bundle.mkdir(parents=True)
        packages=[]
        for name,sha in sorted(baseline['artifacts'].items()):
            if '/' in name or digest(args.packages/name)!=sha:raise ValueError('camera package digest differs')
            doc,_=load_archive(args.packages/name)
            if doc['id'] not in ('foundation','a5CLI','photo-enhance','devtools-ui'):raise ValueError('unknown package')
            file=output/name
            shutil.copyfile(args.packages/name,file)
            signature=output/(name+'.sig')
            sign(private,file,signature)
            dest=bundle if doc['id'] in ('foundation','a5CLI') else optional
            shutil.copyfile(file,dest/name)
            shutil.copyfile(signature,dest/signature.name)
            if dest==bundle:defaults[name]=sha
            packages.append({'id':doc['id'],'version':doc['version'],'archive':name,'sha256':sha})
        write(bundle/'build.json',encode({**baseline,'artifacts':defaults}))
        sign(private,bundle/'build.json',bundle/'build.json.sig')
        for name in HOST_FILES:
            write(workbench/name,(ROOT/name).read_bytes())
            if name.endswith('.command'):(workbench/name).chmod(0o755)
        write(workbench/'workbench/runtime/liba5_warm_reload.so',warm.read_bytes())
        for name in DOCUMENTS:write(workbench/name,(ROOT/name).read_bytes())
        for folder in (workbench/'workbench',optional):
            write(folder/'release-public.pem',public.read_bytes())
            # The offline preview entry also uses the independently generated local key.
            write(folder/'review-public.pem',public.read_bytes())
        camera_launcher='''#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
printf '请输入相机的八位机身标识（USB 产品名中的后八位）\n'
read -r camera_id
exec node workbench/local-server.mjs --camera "$camera_id" --release-key workbench/release-public.pem
'''
        write(workbench/'workbench/Start-Camera.command',camera_launcher)
        (workbench/'workbench/Start-Camera.command').chmod(0o755)
        write(workbench/'README.md',(ROOT/'release/README.md').read_bytes())
        write(workbench/'workbench/QUICKSTART.md',(ROOT/'release/QUICKSTART.md').read_bytes())
        write(optional/'README.md','照片强化和工程界面为可选能力。选择 .tar.gz 和相同名称的 .sig 文件导入本批工作台。\n')
        archive(workbench,output/f'Action5-Workbench-{VERSION}-macOS.zip')
        archive(optional,output/f'Optional-capabilities-{VERSION}.zip')
        if sys.platform == 'darwin':
            disk = temp/'disk'
            app = disk/'Action5 Workbench.app'
            resources = app/'Contents/Resources'
            shutil.copytree(workbench, resources/'Action5-Workbench')
            macos = app/'Contents/MacOS'
            macos.mkdir(parents=True)
            launcher = macos/'launch'
            launcher.write_text('#!/bin/sh\nset -eu\napp_dir=$(CDPATH= cd "$(dirname "$0")/../Resources/Action5-Workbench" && pwd)\nexec /usr/bin/open -a Terminal "$app_dir/workbench/Start-Camera.command"\n')
            launcher.chmod(0o755)
            write(app/'Contents/Info.plist',plistlib.dumps({
                'CFBundleName':'Action5 Workbench','CFBundleIdentifier':'local.action5.workbench',
                'CFBundleExecutable':'launch','CFBundlePackageType':'APPL',
                'CFBundleShortVersionString':VERSION,'CFBundleVersion':'1',
                'NSHighResolutionCapable':True}))
            write(disk/'开始使用.md',(ROOT/'release/QUICKSTART.md').read_bytes())
            (disk/'Applications').symlink_to('/Applications')
            subprocess.run(['hdiutil','create','-quiet','-format','UDZO',
                            '-volname','Action5 Workbench local','-srcfolder',str(disk),
                            str(output/f'Action5-Workbench-{VERSION}-macOS.dmg')],check=True)


        source=temp/'action5_enhance'
        names=source_files()
        for name in names:
            write(source/name,(ROOT/name).read_bytes())
            (source/name).chmod((ROOT/name).stat().st_mode & 0o777)
        write(source/'README.md',(ROOT/'release/README.md').read_bytes())
        with (source/'RELEASE_ALLOWLIST.csv').open('w',newline='') as handle:
            old={row['file']:row for row in csv.DictReader((ROOT/'RELEASE_ALLOWLIST.csv').open())}
            writer=csv.DictWriter(handle,fieldnames=('file','source','license','status'),lineterminator='\n')
            writer.writeheader()
            writer.writerows(old[name] for name in names)
        write(source/'SOURCE_REVISION',source_revision+'\n')
        write(source/'source-inventory.json',encode({name:{'sha256':digest(source/name),
            'bytes':(source/name).stat().st_size} for name in [*names,'SOURCE_REVISION']}))
        source_tree_sha256=digest(source/'source-inventory.json')
        archive(source,output/f'action5-enhance-source-{VERSION}.zip')

        runtime_manifest={file.relative_to(workbench).as_posix():{'sha256':digest(file),'bytes':file.stat().st_size}
                          for file in sorted(workbench.rglob('*')) if file.is_file()}
        write(output/'workbench-inventory.json',encode(runtime_manifest))
        inventories={}
        for file in sorted(output.iterdir()):
            if file.suffix=='.zip' or file.name.endswith('.tar.gz'):
                inventories[file.name]=scan(file,set(elves))
        write(output/'release-inventory.json',encode(inventories))
        sums=''.join(f'{digest(p)}  {p.name}\n' for p in sorted(output.iterdir()) if p.is_file())
        write(output/'SHA256SUMS',sums)
        manifest={'schema':1,'channel':'local-candidate','workbench':VERSION,'profile':PROFILE,
                  'packages':packages,'signing':'local-ephemeral-ed25519','source_revision':source_revision,'source_tree_sha256':source_tree_sha256,
                  'public_key_spki_sha256':(output/'PUBLIC_KEY_SHA256').read_text().strip(),
                  'artifacts':{p.name:{'sha256':digest(p),'bytes':p.stat().st_size}
                               for p in sorted(output.iterdir()) if p.is_file()}}
        write(output/'release.json',encode(manifest))
        sign(private,output/'release.json',output/'release.json.sig')
    print(output)


if __name__=='__main__':
    main()
