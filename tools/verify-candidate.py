#!/usr/bin/env python3
"""Verify a local candidate against an explicitly supplied public key."""
import argparse, hashlib, json, plistlib, re, subprocess, sys, zipfile, tempfile
from pathlib import Path
from audit_candidate import scan
from signing_identity import validate_descriptor,strict_json
from candidate_policy import TARGET_CHANNEL, make_target_config, validate_phase_b_policy, validate_release_policy, validate_target_version
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'foundation/host'))
from packages import load_archive

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('candidate',type=Path); parser.add_argument('--public-key',type=Path,required=True); args=parser.parse_args()
base=args.candidate.resolve(strict=True); key=args.public_key.resolve(strict=True)
def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def der(path):
    js="const c=require('node:crypto'),f=require('node:fs');const k=c.createPublicKey(f.readFileSync(process.argv[1]));if(k.asymmetricKeyType!=='ed25519')throw Error('Expected Ed25519 public key');process.stdout.write(k.export({type:'spki',format:'der'}));"
    return subprocess.check_output(['node','-e',js,str(path)])
def top(name):
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name): raise ValueError('invalid release artifact name')
    path=base/name
    if path.is_symlink() or not path.is_file(): raise ValueError('indirect release artifact')
    return path

subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(base/'release.json'),str(key),str(base/'release.json.sig')],check=True)
release=strict_json((base/'release.json').read_bytes())
target_test=release.get('channel')==TARGET_CHANNEL
if release.get('channel') not in {'local-candidate',TARGET_CHANNEL} or release.get('schema')!=1: raise SystemExit('Unsupported release manifest')
if target_test:
    if release.get('signing')!='project-release-ed25519':raise SystemExit('Target-test requires the project long-term release signing identity')
    try: validate_release_policy(release)
    except ValueError as error: raise SystemExit(str(error))
    try: validate_target_version(release.get('workbench'))
    except ValueError as error: raise SystemExit(str(error))
elif 'target_test' in release or 'publishable' in release or '-target.' in str(release.get('workbench','')): raise SystemExit('Ordinary release must not contain target-test policy')
phase_b_present='phase_b_policy' in release
phase_b=release.get('phase_b_policy')
if target_test and int(release['workbench'].rsplit('.',1)[1]) >= 2 and not phase_b_present:
    raise SystemExit(release['workbench']+' requires the signed Phase B preview policy')
if phase_b_present:
    if not target_test: raise SystemExit('Ordinary release must not contain Phase B policy')
    if phase_b is None: raise SystemExit('Phase B policy must be an object')
    try: validate_phase_b_policy(phase_b)
    except ValueError as error: raise SystemExit(str(error))
key_hash=hashlib.sha256(der(key)).hexdigest()
if release.get('public_key_spki_sha256') and release['public_key_spki_sha256']!=key_hash: raise SystemExit('Explicit public key does not match candidate signing key')
# Legacy rc.5/rc.6 candidates omit identity. New formal candidates bind the separately supplied key to immutable metadata.
if release.get('signing')=='project-release-ed25519':
    identity=release.get('identity')
    if not isinstance(identity,dict) or any(identity.get(k)!=v for k,v in {'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release','public_key_spki_sha256':key_hash}.items()): raise SystemExit('Invalid release signing identity')
    meta=identity.get('metadata_file'); expected=identity.get('metadata_sha256')
    if meta!='release-identity.json' or not isinstance(expected,str) or digest(top(meta))!=expected: raise SystemExit('Release identity metadata differs')
    validate_descriptor(top(meta).read_bytes())
    if strict_json(top(meta).read_bytes())!= {k:v for k,v in identity.items() if k not in {'metadata_file','metadata_sha256'}}: raise SystemExit('Release identity metadata is inconsistent')
    expected_policy=make_target_config(release['workbench'],release['profile'])['activation_policy'] if target_test else {'target_adapters':'disabled','hardware_acceptance':'not-performed','default_launcher':'offline-preview'}
    if release.get('activation_policy')!=expected_policy:raise SystemExit('Missing explicit target activation policy')
    if release.get('macos_signing')!={'developer_id':'not-performed','notarization':'not-performed'}: raise SystemExit('Missing explicit macOS signing status')
members=release['artifacts']
if any(p.is_symlink() or not p.is_file() for p in base.iterdir()):raise SystemExit('Unexpected non-file candidate top-level entry')
actual={p.name for p in base.iterdir()}
if actual != set(members)|{'release.json','release.json.sig'}: raise SystemExit('Unexpected or missing candidate top-level artifact')
for name,pin in members.items():
    data=top(name).read_bytes()
    if len(data)!=pin['bytes'] or hashlib.sha256(data).hexdigest()!=pin['sha256']: raise SystemExit('Candidate checksum differs: '+name)
    if name.endswith('.tar.gz'): subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(top(name)),str(key),str(top(name+'.sig'))],check=True)
packages=release.get('packages',[])
if len(packages)!=4 or {r.get('id') for r in packages}!={'foundation','a5CLI','photo-enhance','devtools-ui'} or len({r.get('archive') for r in packages})!=4:raise SystemExit('Invalid candidate four-package cohort')
archives=set()
for row in packages:
    file=top(row['archive']);document,_=load_archive(file);archives.add(file.name)
    if document['id']!=row['id'] or document['version']!=row.get('version') or digest(file)!=row.get('sha256'):raise SystemExit('Candidate package identity differs from manifest')
    expected_version='0.5.2' if target_test and release.get('cohort') == {name:'0.5.2' for name in ('foundation','a5CLI','photo-enhance','devtools-ui')} else '0.5.1'
    if release.get('signing')=='project-release-ed25519' and document['version']!=expected_version:raise SystemExit('Unexpected formal SDK cohort version')
if release.get('native_package'):
    sys.path.insert(0,str(ROOT/'foundation/runtime'))
    from capability_manifest import archive_bytes
    native=release['native_package'];file=top(native['archive']);archive_bytes(file.read_bytes(),False);archives.add(file.name)
    if digest(file)!=native.get('sha256') or digest(top(native['signature']))!=native.get('signature_sha256'):raise SystemExit('Native candidate package differs')
    if phase_b is not None:
        doc,_=archive_bytes(file.read_bytes(),False)
        if doc.get('id')!=phase_b['package']['id'] or doc.get('version')!=phase_b['package']['version'] or native.get('sha256')!=phase_b['package']['archive_sha256']:
            raise SystemExit('Phase B policy native package differs')
elif phase_b is not None: raise SystemExit('Phase B policy requires its native package')
if {name for name in members if name.endswith('.tar.gz')}!=archives:raise SystemExit('Unexpected candidate capability archive')
workbench_zips=[top(name) for name in members if re.fullmatch(r'Action5-Workbench-[A-Za-z0-9_.-]+-macOS\.zip',name)]
if len(workbench_zips)!=1: raise SystemExit('Expected exactly one Workbench ZIP')
with zipfile.ZipFile(workbench_zips[0]) as bundle:
    prefix='Action5-Workbench/workbench/'
    names={item.filename for item in bundle.infolist() if not item.is_dir()}
    config_name=prefix+'target-test.json'; signature_name=config_name+'.sig'
    phase_b_name=prefix+'phase-b-preview.json'; phase_b_signature_name=phase_b_name+'.sig'
    build_name='Action5-Workbench/dist/workbench-acceptance/build.json'
    build_signature_name=build_name+'.sig'
    if build_name not in names or build_signature_name not in names: raise SystemExit('Workbench default build declaration is missing')
    default_build=strict_json(bundle.read(build_name))
    with tempfile.TemporaryDirectory(prefix='a5-verify-default-build-') as folder:
        build=Path(folder)/'build.json'; signature=Path(folder)/'build.json.sig'
        build.write_bytes(bundle.read(build_name)); signature.write_bytes(bundle.read(build_signature_name))
        subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(build),str(key),str(signature)],check=True)
    if target_test:
        if config_name not in names or signature_name not in names: raise SystemExit('Target-test Workbench config is missing')
        config=strict_json(bundle.read(config_name))
        try: validate_release_policy(config)
        except ValueError as error: raise SystemExit(str(error))
        expected=make_target_config(release['workbench'],release['profile'])
        if config!=expected: raise SystemExit('Target-test Workbench config differs from release policy')
        if default_build.get('target_test_policy')!=expected: raise SystemExit('Target-test default build policy differs from release policy')
        with tempfile.TemporaryDirectory(prefix='a5-verify-target-config-') as folder:
            policy=Path(folder)/'target-test.json'; signature=Path(folder)/'target-test.json.sig'
            policy.write_bytes(bundle.read(config_name)); signature.write_bytes(bundle.read(signature_name))
            subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(policy),str(key),str(signature)],check=True)
        launch=bundle.read(prefix+'Start-Camera.command').decode('utf-8')
        if launch!='#!/bin/sh\nset -eu\ncd "$(dirname "$0")/.."\nexec python3 -I -B workbench/target_test.py\n': raise SystemExit('Target-test camera launcher differs')
        if b'TARGET TEST / NOT FOR PUBLICATION' not in bundle.read(prefix+'web/index.html'): raise SystemExit('Target-test Workbench banner is missing')
        if phase_b is not None:
            if phase_b_name not in names or phase_b_signature_name not in names: raise SystemExit('Phase B Workbench policy is missing')
            policy=strict_json(bundle.read(phase_b_name))
            if policy!=phase_b or default_build.get('phase_b_policy')!=phase_b: raise SystemExit('Phase B signed policies differ')
            with tempfile.TemporaryDirectory(prefix='a5-verify-phase-b-config-') as folder:
                source=Path(folder)/'phase-b-preview.json'; signature=Path(folder)/'phase-b-preview.json.sig'
                source.write_bytes(bundle.read(phase_b_name)); signature.write_bytes(bundle.read(phase_b_signature_name))
                subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(source),str(key),str(signature)],check=True)
        elif phase_b_name in names or phase_b_signature_name in names or 'phase_b_policy' in default_build: raise SystemExit('Phase B policy requires the root release policy')
    elif config_name in names or signature_name in names or phase_b_name in names or phase_b_signature_name in names or 'target_test_policy' in default_build or 'phase_b_policy' in default_build: raise SystemExit('Ordinary Workbench must not contain target-test config')
allowed=strict_json(top('component-inventory.json').read_bytes());entries=len(scan(base/'release.json',set(allowed)))
for name in members:
    if not name.endswith(('.dmg','.zip','.tar.gz')):entries+=len(scan(top(name),set(allowed)))
for name in members:
    if name.endswith('.dmg') and sys.platform=='darwin':
        raw=subprocess.check_output(['hdiutil','attach','-readonly','-nobrowse','-plist',str(top(name))]); mounted=[Path(e['mount-point']) for e in plistlib.loads(raw)['system-entities'] if 'mount-point' in e]
        if len(mounted)!=1: raise ValueError('unexpected disk image mount')
        try:
            for file in mounted[0].rglob('*'):
                if file.is_symlink():
                    if file==mounted[0]/'Applications' and file.readlink()==Path('/Applications'): continue
                    raise ValueError('unexpected disk image link')
                if file.is_file(): entries+=len(scan(file,set(allowed)))
        finally: subprocess.run(['hdiutil','detach','-quiet',str(mounted[0])],check=True)
    if name.endswith(('.zip','.tar.gz')): entries+=len(scan(top(name),set(allowed)))
if release.get('rollback'):
    rollback=release['rollback'];artifact=rollback.get('artifact')
    if rollback.get('plan')!='rollback-plan.json' or rollback.get('hardware_validated') is not False or not isinstance(artifact,str):raise SystemExit('Invalid rollback declaration')
    subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(top('rollback-plan.json')),str(key),str(top('rollback-plan.json.sig'))],check=True)
    top_plan=top('rollback-plan.json').read_bytes()
    with zipfile.ZipFile(top(artifact)) as bundle,tempfile.TemporaryDirectory(prefix='a5-verify-rollback-') as folder:
        names={item.filename for item in bundle.infolist() if not item.is_dir()}
        if any(len(Path(name).parts)!=2 or Path(name).parts[0]!='Action5-rollback' or '..' in Path(name).parts for name in names):raise SystemExit('Unexpected rollback archive layout')
        if bundle.read('Action5-rollback/rollback-plan.json')!=top_plan:raise SystemExit('Rollback plan differs from separately signed copy')
        plan=strict_json(top_plan);rows=plan.get('packages',[])
        expected={'foundation','a5CLI','photo-enhance','devtools-ui'}
        if plan.get('hardware_validated') is not False or len(rows)!=4 or {r.get('id') for r in rows}!=expected:raise SystemExit('Invalid rollback cohort')
        if len({r['archive'] for r in rows})!=4 or len({r['signature'] for r in rows})!=4:raise SystemExit('Rollback cohort repeats an archive or signature')
        allowed_names={'rollback-public.pem','rollback-plan.json','baseline-release.json','baseline-release.json.sig'}
        for row in rows:
            for field in ('archive','signature'):
                value=row.get(field)
                if not isinstance(value,str) or not re.fullmatch('[A-Za-z0-9_.-]+',value):raise SystemExit('Invalid rollback member name')
                allowed_names.add(value)
        if names!={'Action5-rollback/'+name for name in allowed_names}:raise SystemExit('Unexpected rollback member set')
        temp=Path(folder)
        for name in allowed_names:(temp/name).write_bytes(bundle.read('Action5-rollback/'+name))
        old_key=temp/'rollback-public.pem';old_hash=hashlib.sha256(der(old_key)).hexdigest()
        if old_hash!=plan.get('rollback_public_key_spki_sha256') or old_hash!=rollback.get('public_key_spki_sha256'):raise SystemExit('Rollback public key fingerprint differs')
        if digest(temp/'baseline-release.json')!=rollback.get('baseline_release_sha256') or digest(temp/'baseline-release.json')!=plan.get('rollback_baseline_release_sha256'):raise SystemExit('Rollback baseline release differs')
        subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(temp/'baseline-release.json'),str(old_key),str(temp/'baseline-release.json.sig')],check=True)
        original=strict_json((temp/'baseline-release.json').read_bytes())
        for row in rows:
            source=temp/row['archive'];signature=temp/row['signature']
            document,_=load_archive(source)
            if document['id']!=row['id'] or document['version']!=row.get('version'):raise SystemExit('Rollback package manifest identity differs from plan')
            if digest(source)!=row.get('sha256') or digest(signature)!=row.get('signature_sha256'):raise SystemExit('Rollback archive or signature checksum differs')
            if original.get('artifacts',{}).get(row['archive'],{}).get('sha256')!=row['sha256']:raise SystemExit('Rollback package differs from original signed baseline')
            subprocess.run(['node',str(ROOT/'tools/verify-release.mjs'),str(source),str(old_key),str(signature)],check=True)

print(json.dumps({'signature':'verified','artifacts':len(members),'expanded_entries':entries,'camera_elf_count':len(allowed),'resources':'excluded'},sort_keys=True))
