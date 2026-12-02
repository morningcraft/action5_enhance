#!/usr/bin/env python3
"""Assemble a new local candidate; never overwrite a prior candidate."""
import argparse, csv, hashlib, json, os, plistlib, shutil, subprocess, sys, tarfile, tempfile, zipfile, stat
from pathlib import Path
from audit_candidate import known_elf, scan
from signing_identity import validate_descriptor, strict_json
from candidate_policy import make_phase_b_policy, make_target_config, validate_phase_b_policy, validate_release_policy, validate_target_version, PHASE_B_VERSIONS, CONTROLLER_TARGET_VERSIONS

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'foundation/host'))
from packages import PROFILE, load_archive

EXCLUDE={'release/CODEX_TARGET6_TASK.md','foundation/sdk/OFFLINE_CLOSEOUT.md','foundation/sdk/OFFLINE_CLOSEOUT_FIXES.md','foundation/sdk/PHASE_B_CONTROL_CONTRACT.md','CURRENT_STATE.md','tools/camera_acceptance.py','tools/build-workbench-review.mjs'}
DOCUMENTS=('LICENSE','NOTICE.md','THIRD_PARTY.md','RIGHTS_REVIEW.md','REPRODUCE.md','LICENSES/GPL-3.0-or-later.txt','LICENSES/CC-BY-SA-4.0.txt','REUSE.toml','third_party/ZIG-LICENSE.txt','third_party/MUSL-COPYRIGHT.txt','release/SIGNING.md','release/ROLLBACK_PLAN.md')
CORE_HOST=('workbench/local-server.mjs','workbench/prep-process.mjs','workbench/package_bridge.py','workbench/device_host.py','workbench/storage_gate.py','workbench/web/app.js','workbench/web/index.html','workbench/web/style.css','workbench/Start-Offline.command','workbench/Start-Camera.command','workbench/Start-Menu.command','workbench/Start.command','workbench/README.md','workbench/SUPPORT_MATRIX.md','workbench/release-public.pem','workbench/review-public.pem','foundation/host/camera_lifecycle.py','foundation/host/device_services.py','foundation/host/warm_reload.py','workbench/runtime/warm_launch.py','foundation/host/file_transaction.py','foundation/host/lifecycle.py','foundation/host/packages.py','foundation/host/workbench_device.py','foundation/runtime/profile.json','foundation/prep/bridge.py','foundation/prep/boot.py','foundation/prep/routes.py','foundation/prep/usb_state.py','foundation/prep/manifests/self-built-engineering-2026-12-01.json','foundation/prep/edl.py','foundation/prep/images.py','foundation/prep/prepare.py','foundation/prep/restore.py','foundation/prep/usb_devices.py','foundation/prep/README.md','foundation/prep/abl_derive.py','foundation/prep/abl/__init__.py','foundation/prep/abl/abl_common.py','foundation/prep/abl/abl_patch.py','foundation/prep/abl/specs/cand_c_w22_minimal.json','third_party/python/README.md','third_party/python/edlclient-3.62-colorama-0.4.6.tar.gz','third_party/python/EDLCLIENT-LICENSE-GPL-3.0.txt','third_party/python/COLORAMA-LICENSE-BSD-3-Clause.txt','tools/lifecycle.py','tools/adb_transport.py')
TARGET_HOST=('workbench/target_test.py','workbench/target_gate.py','tools/candidate_policy.py')
PHASE_B_HOST=('workbench/phase_b_controller.py','workbench/phase_b_target.py','workbench/Start-PhaseB.command','release/PHASE_B_CONTROL_TEST_PLAN.md')
NATIVE_TOOLS={'tools/a5ext','tools/build-capability-runtime.py','tools/verify-capability.mjs'}

def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def encode(value): return (json.dumps(value,sort_keys=True,ensure_ascii=False,indent=2)+'\n').encode()
def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data.encode() if isinstance(data,str) else data)
def archive(root,output):
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for path in sorted(root.rglob('*')):
            if not path.is_file(): continue
            if path.is_symlink(): raise ValueError('source contains indirect file')
            info=zipfile.ZipInfo(path.relative_to(root.parent).as_posix(),(2026,11,22,0,0,0)); info.create_system=3
            info.external_attr=((0o100755 if os.access(path,os.X_OK) else 0o100644)<<16); info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,path.read_bytes())
def source_files():
    with (ROOT/'RELEASE_ALLOWLIST.csv').open() as f: rows=list(csv.DictReader(f))
    names=[r['file'] for r in rows if r['file'] not in EXCLUDE]
    for name in names:
        file=ROOT/name
        if file.resolve()!=file or not file.is_file() or Path(name).is_absolute() or '..' in Path(name).parts: raise ValueError('invalid source allowlist entry: '+name)
    return sorted(names),{r['file']:r for r in rows}
def host_files(allowed):
    wanted=set(CORE_HOST)
    # Keep newly allowlisted Foundation-owned runtime/session modules in the
    # source snapshot without making the candidate assembler guess their names.
    wanted.update(name for name in allowed if name.startswith('foundation/sdk/') or name.startswith('foundation/runtime/') or name in NATIVE_TOOLS)
    return sorted(n for n in wanted if n in allowed and (ROOT/n).is_file())
def target_notice(content):
    return ('# TARGET TEST / NOT FOR PUBLICATION\n\n此包仅供已授权实验机 Phase A 四包迁移与回滚测试；签名仅证明来源和完整性，不代表硬件验收或发布许可。\n\n'+content)
def sign(private,source,target): subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(source),str(private),str(target)],check=True)
def public_der(public):
    js="const c=require('node:crypto'),f=require('node:fs');const k=c.createPublicKey(f.readFileSync(process.argv[1]));if(k.asymmetricKeyType!=='ed25519')throw Error('Expected Ed25519 public key');process.stdout.write(k.export({type:'spki',format:'der'}));"
    return subprocess.check_output(['node','-e',js,str(public)])
def formal_identity(private,public,identity):
    if any(private.resolve().is_relative_to(p.resolve()) for p in (ROOT,ROOT.parent/'action_reverse')):raise ValueError('release private key must remain outside source repositories')
    info=private.lstat()
    if private.resolve()!=private.absolute() or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('release private key requires a regular owner-only 0600 file')
    js="const c=require('node:crypto'),f=require('node:fs');const k=c.createPrivateKey(f.readFileSync(process.argv[1]));if(k.asymmetricKeyType!=='ed25519')throw Error('Expected Ed25519 private key');process.stdout.write(c.createPublicKey(k).export({type:'spki',format:'der'}));"
    if subprocess.check_output(['node','-e',js,str(private)])!=public_der(public): raise ValueError('signing private and public keys do not match')
    doc=validate_descriptor(identity.read_bytes()); required={'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release'}
    if any(doc.get(k)!=v for k,v in required.items()): raise ValueError('invalid release signing identity descriptor')
    fingerprint=hashlib.sha256(public_der(public)).hexdigest()
    if doc.get('public_key_spki_sha256')!=fingerprint: raise ValueError('identity public key fingerprint differs')
    if doc.get('key_id')!=fingerprint[:16]: raise ValueError('identity key_id differs')
    return doc,fingerprint
def ephemeral_key(temp):
    private=temp/'signing-private.pem'; public=temp/'release-public.pem'
    js="const c=require('node:crypto'),f=require('node:fs');const k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600});f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));"
    subprocess.run(['node','-e',js,str(private),str(public)],check=True)
    return private,public,hashlib.sha256(public_der(public)).hexdigest()
def git_revision(allow_dirty):
    if not (ROOT/'.git').exists(): return (ROOT/'SOURCE_REVISION').read_text().strip()
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(); dirty=subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip()
    if dirty and not allow_dirty: raise ValueError('candidate source tree is dirty; formal candidates require a clean revision')
    return revision+('-dirty-review' if dirty else '')
def rollback_bundle(baseline, public, destination, version):
    """Preserve (never re-sign) the complete old four-package cohort for an offline rollback."""
    old=baseline.resolve(strict=True); old_key=public.resolve(strict=True)
    subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(old/'release.json'),str(old_key),str(old/'release.json.sig')],check=True)
    manifest=json.loads((old/'release.json').read_bytes()); old_hash=hashlib.sha256(public_der(old_key)).hexdigest()
    if manifest.get('public_key_spki_sha256') not in (None,old_hash): raise ValueError('rollback public key differs from old release identity')
    scratch=tempfile.TemporaryDirectory(prefix='a5-rollback-'); rollback=Path(scratch.name)/'Action5-rollback';rollback.mkdir();records=[]
    expected={'foundation','a5CLI','photo-enhance','devtools-ui'}
    for name,pin in manifest.get('artifacts',{}).items():
        if not name.endswith('.tar.gz'): continue
        archive_file=old/name; signature=old/(name+'.sig')
        if not archive_file.is_file() or not signature.is_file() or digest(archive_file)!=pin['sha256']: raise ValueError('rollback archive differs from old release')
        subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(archive_file),str(old_key),str(signature)],check=True)
        doc,_=load_archive(archive_file)
        if doc['id'] not in expected: raise ValueError('unexpected rollback package')
        shutil.copyfile(archive_file,rollback/name); shutil.copyfile(signature,rollback/signature.name)
        records.append({'id':doc['id'],'version':doc['version'],'archive':name,'sha256':pin['sha256'],'signature':signature.name,'signature_sha256':digest(signature)})
    if len(records)!=4 or {row['id'] for row in records}!=expected: raise ValueError('rollback baseline must provide exactly the old four packages')
    shutil.copyfile(old_key,rollback/'rollback-public.pem')
    shutil.copyfile(old/'release.json',rollback/'baseline-release.json')
    shutil.copyfile(old/'release.json.sig',rollback/'baseline-release.json.sig')
    plan={'schema':1,'kind':'action5-four-package-rollback','rollback_baseline_release_sha256':digest(old/'release.json'),'rollback_baseline_source_revision':manifest.get('source_revision'),'rollback_baseline_signing':manifest.get('signing'),'rollback_public_key_spki_sha256':old_hash,'packages':sorted(records,key=lambda x:x['id']),'sequence':['quiesce-native-capabilities','remove-all-native-capabilities','atomic-four-package-cohort-downgrade','preserve-existing-lut-settings-and-media','verify-package-state'],'hardware_validated':False,'notice':'Offline rollback artifact only; no hardware rollback was validated.'}
    write(rollback/'rollback-plan.json',encode(plan));write(destination/'rollback-plan.json',encode(plan));archive(rollback,destination/f'Action5-rollback-{version}.zip');scratch.cleanup()
    return plan
def registered_elfs(archive_file, label):
    from elf_inventory import inventory
    result={}
    with tarfile.open(archive_file) as archive:
        for item in archive:
            if not item.isfile(): continue
            data=archive.extractfile(item).read()
            if data.startswith(b'\x7fELF'):
                result[hashlib.sha256(data).hexdigest()]={'package':label,'member':item.name,**inventory(data)}
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--zig',default='zig'); p.add_argument('--packages',type=Path,required=True); p.add_argument('--output',type=Path,required=True); p.add_argument('--version',default='1.1.0-rc.1'); p.add_argument('--target-test',action='store_true'); p.add_argument('--phase-b-preview',action='store_true'); p.add_argument('--baseline',type=Path); p.add_argument('--signing-private-key',type=Path); p.add_argument('--signing-public-key',type=Path); p.add_argument('--signing-identity',type=Path); p.add_argument('--ephemeral-review',action='store_true'); p.add_argument('--allow-dirty-review',action='store_true'); p.add_argument('--native-package',type=Path); p.add_argument('--native-signature',type=Path); p.add_argument('--rollback-baseline',type=Path); p.add_argument('--rollback-public-key',type=Path); a=p.parse_args(); output=a.output.absolute()
    if output.exists(): raise ValueError('choose a new candidate output directory')
    import re
    if a.target_test:
        validate_target_version(a.version)
    elif not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[0-9]+)?',a.version):raise ValueError('invalid candidate version')
    formal=(a.signing_private_key,a.signing_public_key,a.signing_identity)
    if a.target_test and a.ephemeral_review: raise ValueError('target-test candidates require the project release signing identity')
    if a.ephemeral_review and any(formal): raise ValueError('--ephemeral-review cannot use a release signing identity')
    if not a.ephemeral_review and not all(formal): raise ValueError('formal candidates require --signing-private-key, --signing-public-key, and --signing-identity')
    if a.allow_dirty_review and not a.ephemeral_review: raise ValueError('--allow-dirty-review requires --ephemeral-review')
    if a.native_signature and not a.native_package: raise ValueError('--native-signature requires --native-package')
    if a.phase_b_preview:
        if not a.target_test or a.version not in PHASE_B_VERSIONS: raise ValueError('--phase-b-preview requires --target-test and an explicitly supported target.2 through target.6 version')
        if not a.native_package: raise ValueError('--phase-b-preview requires --native-package')
        native_input=a.native_package.resolve(strict=True)
        if native_input.suffixes[-2:]!=['.tar','.gz']: raise ValueError('native package must be a .tar.gz archive')
        sys.path.insert(0,str(ROOT/'foundation/runtime'))
        from capability_manifest import archive_bytes
        native_manifest,_=archive_bytes(native_input.read_bytes(),False)
        if native_manifest.get('id')!='sdk-example-preview-marker' or native_manifest.get('version')!='0.1.0':
            raise ValueError('--phase-b-preview requires sdk-example-preview-marker 0.1.0')
        phase_b_policy=make_phase_b_policy(a.version,PROFILE,digest(native_input))
        validate_phase_b_policy(phase_b_policy)
    else:
        phase_b_policy=None
    target_two_or_later=a.target_test and int(a.version.rsplit('.',1)[1]) >= 2
    if target_two_or_later and phase_b_policy is None:
        raise ValueError(a.version+' requires --phase-b-preview and its native preview package')
    if a.baseline is None:
        a.baseline=ROOT/('release/native-sdk-baseline-0.5.3.json' if a.target_test and int(a.version.rsplit('.',1)[1])>=5 else 'release/native-sdk-baseline-0.5.2.json' if target_two_or_later else 'release/native-sdk-baseline-0.5.1.json')
    if bool(a.rollback_baseline)!=bool(a.rollback_public_key): raise ValueError('--rollback-baseline and --rollback-public-key must be supplied together')
    if not a.baseline.is_file(): raise ValueError('baseline file is required: '+str(a.baseline))
    baseline=json.loads(a.baseline.read_bytes()); package_build=json.loads((a.packages/'build.json').read_bytes())
    if baseline.get('profile')!=PROFILE or baseline.get('protocol')!=2 or package_build!=baseline: raise ValueError('packages differ from the explicit verified baseline')
    target_config=make_target_config(a.version,PROFILE) if a.target_test else None
    if target_config: validate_release_policy(target_config)
    output.mkdir(parents=True); revision=git_revision(a.allow_dirty_review)
    write(output/'BUILD_ENVIRONMENT.json',encode({'node':subprocess.check_output(['node','--version'],text=True).strip(),'python':sys.version.split()[0],'camera_compiler':'Zig 0.16.0','host':sys.platform})); write(output/'build-baseline.json',encode(baseline))
    for doc in DOCUMENTS:
        if '/' not in doc: write(output/doc,(ROOT/doc).read_bytes())
    with tempfile.TemporaryDirectory(prefix='a5-local-release-') as tempdir:
        temp=Path(tempdir)
        if a.ephemeral_review: private,public,key_hash=ephemeral_key(temp); identity=None; signing='local-ephemeral-ed25519'
        else:
            private=a.signing_private_key.resolve(strict=True); public=a.signing_public_key.resolve(strict=True); identity,key_hash=formal_identity(private,public,a.signing_identity.resolve(strict=True)); signing='project-release-ed25519'; write(output/'release-identity.json',encode(identity))
        write(output/'release-public.pem',public.read_bytes()); write(output/'PUBLIC_KEY_SHA256',key_hash+'\n')
        warm=temp/'liba5_warm_reload.so'; subprocess.run([sys.executable,str(ROOT/'tools/build-warm-runtime.py'),'--zig',a.zig,'--output',str(warm)],check=True)
        from elf_inventory import inventory
        elves=known_elf(a.packages); elves[digest(warm)]={'package':'installer-runtime','member':warm.name,**inventory(warm.read_bytes())}
        workbench=temp/'Action5-Workbench'; optional=temp/'Optional-capabilities'; optional.mkdir(); bundle=workbench/'dist/workbench-acceptance'; bundle.mkdir(parents=True); defaults={}; packages=[]
        expected={'foundation','a5CLI','photo-enhance','devtools-ui'}
        expected_versions=target_config['cohort'] if target_two_or_later else {key:'0.5.1' for key in expected}
        for name,sha in sorted(baseline['artifacts'].items()):
            if '/' in name or digest(a.packages/name)!=sha: raise ValueError('camera package digest differs')
            doc,_=load_archive(a.packages/name)
            if doc['id'] not in expected or doc['version']!=expected_versions[doc['id']]: raise ValueError('candidate requires the exact version-bound four-package cohort')
            target=output/name; shutil.copyfile(a.packages/name,target); sig=output/(name+'.sig'); sign(private,target,sig); dest=bundle if doc['id'] in ('foundation','a5CLI') else optional; shutil.copyfile(target,dest/name); shutil.copyfile(sig,dest/sig.name)
            if dest==bundle: defaults[name]=sha
            packages.append({'id':doc['id'],'version':doc['version'],'archive':name,'sha256':sha})
        if {row['id'] for row in packages}!=expected: raise ValueError('baseline must contain exactly four packages')
        default_build={**baseline,'artifacts':defaults}
        if target_config: default_build['target_test_policy']=target_config
        if phase_b_policy: default_build['phase_b_policy']=phase_b_policy
        write(bundle/'build.json',encode(default_build)); sign(private,bundle/'build.json',bundle/'build.json.sig')
        names,allowlist=source_files()
        required_host=(set(TARGET_HOST) if a.target_test else set()) | (set(PHASE_B_HOST) if a.version in CONTROLLER_TARGET_VERSIONS else set())
        missing_host=required_host-set(names)
        if missing_host: raise ValueError('target-test source allowlist missing: '+', '.join(sorted(missing_host)))
        for name in host_files(set(names)) + (sorted(TARGET_HOST) if a.target_test else []) + (list(PHASE_B_HOST) if a.version in CONTROLLER_TARGET_VERSIONS else []):
            write(workbench/name,(ROOT/name).read_bytes())
            if name.endswith(('.command','a5ext')): (workbench/name).chmod(0o755)
        write(workbench/'workbench/runtime/liba5_warm_reload.so',warm.read_bytes())
        for doc in DOCUMENTS: write(workbench/doc,(ROOT/doc).read_bytes())
        for folder in (workbench/'workbench',optional): write(folder/'release-public.pem',public.read_bytes()); write(folder/'review-public.pem',public.read_bytes())
        if a.target_test:
            write(workbench/'workbench/target-test.json',encode(target_config)); sign(private,workbench/'workbench/target-test.json',workbench/'workbench/target-test.json.sig')
            if phase_b_policy:
                write(workbench/'workbench/phase-b-preview.json',encode(phase_b_policy)); sign(private,workbench/'workbench/phase-b-preview.json',workbench/'workbench/phase-b-preview.json.sig')
            launch='#!/bin/sh\nset -eu\ncd "$(dirname "$0")/.."\nexec python3 -I -B workbench/target_test.py\n'; write(workbench/'workbench/Start-Camera.command',launch)
            html=(workbench/'workbench/web/index.html').read_text(); html=re.sub(r'<small>[^<]*</small>','<small>'+a.version+'</small>',html,count=1); marker='<header class="topbar">'
            if marker not in html: raise ValueError('target-test banner insertion point is missing')
            (workbench/'workbench/web/index.html').write_text(html.replace(marker,marker+'<div role="alert">TARGET TEST / NOT FOR PUBLICATION</div>',1))
        else:
            launch="#!/bin/sh\nset -eu\necho \"此候选尚未完成目标验收，请使用 Start-Offline.command；真机入口保持关闭。\" >&2\nexit 2\n"; write(workbench/'workbench/Start-Camera.command',launch)
        (workbench/'workbench/Start-Camera.command').chmod(0o755)
        readme=(ROOT/'README.md').read_text(); quickstart=(ROOT/'release/QUICKSTART.md').read_text()
        write(workbench/'README.md',target_notice(readme) if a.target_test else readme); write(workbench/'workbench/QUICKSTART.md',target_notice(quickstart) if a.target_test else quickstart); write(optional/'README.md','照片强化和工程界面为可选能力。选择 .tar.gz 和相同名称的 .sig 文件导入本批工作台。\n')
        if a.target_test:
            plan=ROOT/'release/TARGET_TEST_PLAN.md'
            if not plan.is_file(): raise ValueError('target-test plan is required: '+str(plan))
            write(workbench/'release/TARGET_TEST_PLAN.md',plan.read_bytes())
        archive(workbench,output/f'Action5-Workbench-{a.version}-macOS.zip'); archive(optional,output/f'Optional-capabilities-{a.version}.zip')
        if sys.platform=='darwin':
            disk=temp/'disk'; app=disk/'Action5 Workbench.app'; resources=app/'Contents/Resources'; shutil.copytree(workbench,resources/'Action5-Workbench'); macos=app/'Contents/MacOS'; macos.mkdir(parents=True); launcher=macos/'launch'; launcher.write_text('#!/bin/sh\nset -eu\napp_dir=$(CDPATH= cd "$(dirname "$0")/../Resources/Action5-Workbench" && pwd)\nexec /usr/bin/open -a Terminal "$app_dir/workbench/Start-Offline.command"\n'); launcher.chmod(0o755); write(app/'Contents/Info.plist',plistlib.dumps({'CFBundleName':'Action5 Workbench','CFBundleIdentifier':'local.action5.workbench','CFBundleExecutable':'launch','CFBundlePackageType':'APPL','CFBundleShortVersionString':a.version,'CFBundleVersion':'1','NSHighResolutionCapable':True})); write(disk/'开始使用.md',(ROOT/'release/QUICKSTART.md').read_bytes()); (disk/'Applications').symlink_to('/Applications'); subprocess.run(['hdiutil','create','-quiet','-format','UDZO','-volname','Action5 Workbench local','-srcfolder',str(disk),str(output/f'Action5-Workbench-{a.version}-macOS.dmg')],check=True)
        source=temp/'action5_enhance'
        for name in names: write(source/name,(ROOT/name).read_bytes()); (source/name).chmod((ROOT/name).stat().st_mode&0o777)
        with (source/'RELEASE_ALLOWLIST.csv').open('w',newline='') as handle:
            writer=csv.DictWriter(handle,fieldnames=('file','source','license','status'),lineterminator='\n'); writer.writeheader(); writer.writerows(allowlist[n] for n in names)
        write(source/'SOURCE_REVISION',revision+'\n'); write(source/'source-inventory.json',encode({n:{'sha256':digest(source/n),'bytes':(source/n).stat().st_size} for n in [*names,'SOURCE_REVISION']})); tree_hash=digest(source/'source-inventory.json'); archive(source,output/f'action5-enhance-source-{a.version}.zip')
        native=None
        if a.native_package:
            input_file=a.native_package.resolve(strict=True)
            if input_file.suffixes[-2:]!=['.tar','.gz']: raise ValueError('native package must be a .tar.gz archive')
            target=output/input_file.name; shutil.copyfile(input_file,target); sig=output/(input_file.name+'.sig')
            if a.native_signature: shutil.copyfile(a.native_signature.resolve(strict=True),sig)
            else: sign(private,target,sig)
            subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(target),str(public),str(sig)],check=True); native={'archive':target.name,'sha256':digest(target),'signature':sig.name,'signature_sha256':digest(sig)}
            elves.update(registered_elfs(target,target.name))
        rollback=None
        if a.rollback_baseline:
            rollback=rollback_bundle(a.rollback_baseline,a.rollback_public_key,output,a.version)
            sign(private,output/'rollback-plan.json',output/'rollback-plan.json.sig')
            elves.update(known_elf(a.rollback_baseline))
        write(output/'component-inventory.json',encode(elves))
        write(output/'workbench-inventory.json',encode({f.relative_to(workbench).as_posix():{'sha256':digest(f),'bytes':f.stat().st_size} for f in sorted(workbench.rglob('*')) if f.is_file()})); inventories={}
        for file in sorted(output.iterdir()):
            if file.suffix=='.zip' or file.name.endswith('.tar.gz'): inventories[file.name]=scan(file,set(elves))
        write(output/'release-inventory.json',encode(inventories)); write(output/'SHA256SUMS',''.join(f'{digest(x)}  {x.name}\n' for x in sorted(output.iterdir()) if x.is_file()))
        manifest={'schema':1,'channel':'local-candidate','workbench':a.version,'profile':PROFILE,'packages':packages,'signing':signing,'source_revision':revision,'source_tree_sha256':tree_hash,'public_key_spki_sha256':key_hash,'macos_signing':{'developer_id':'not-performed','notarization':'not-performed'},'activation_policy':{'target_adapters':'disabled','hardware_acceptance':'not-performed','default_launcher':'offline-preview'},'artifacts':{x.name:{'sha256':digest(x),'bytes':x.stat().st_size} for x in sorted(output.iterdir()) if x.is_file()}}
        if a.target_test:
            manifest.update(make_target_config(a.version,PROFILE)); validate_release_policy(manifest)
        if phase_b_policy: manifest['phase_b_policy']=phase_b_policy
        if identity: manifest['identity']={**identity,'metadata_file':'release-identity.json','metadata_sha256':digest(output/'release-identity.json')}
        if native: manifest['native_package']=native
        if rollback: manifest['rollback']={'artifact':f'Action5-rollback-{a.version}.zip','plan':'rollback-plan.json','baseline_release_sha256':rollback['rollback_baseline_release_sha256'],'public_key_spki_sha256':rollback['rollback_public_key_spki_sha256'],'hardware_validated':False}
        write(output/'release.json',encode(manifest)); sign(private,output/'release.json',output/'release.json.sig')
    print(output)
if __name__=='__main__': main()
