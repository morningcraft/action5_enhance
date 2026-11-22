#!/usr/bin/env python3
"""Verify a local candidate against an explicitly supplied public key."""
import argparse, hashlib, json, plistlib, re, subprocess, sys, zipfile, tempfile
from pathlib import Path
from audit_candidate import scan
from signing_identity import validate_descriptor,strict_json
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
if release.get('channel')!='local-candidate' or release.get('schema')!=1: raise SystemExit('Unsupported release manifest')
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
    if release.get('activation_policy')!={'target_adapters':'disabled','hardware_acceptance':'not-performed','default_launcher':'offline-preview'}:raise SystemExit('Missing explicit target activation policy')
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
    if release.get('signing')=='project-release-ed25519' and document['version']!='0.5.1':raise SystemExit('Unexpected formal SDK cohort version')
if release.get('native_package'):
    sys.path.insert(0,str(ROOT/'foundation/runtime'))
    from capability_manifest import archive_bytes
    native=release['native_package'];file=top(native['archive']);archive_bytes(file.read_bytes(),False);archives.add(file.name)
    if digest(file)!=native.get('sha256') or digest(top(native['signature']))!=native.get('signature_sha256'):raise SystemExit('Native candidate package differs')
if {name for name in members if name.endswith('.tar.gz')}!=archives:raise SystemExit('Unexpected candidate capability archive')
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
