"""Test-only Phase A gates. All helpers are side-effect free except local reads."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from candidate_policy import validate_release_policy,validate_phase_b_policy,TARGET_PHASE

BANNER='TARGET TEST / NOT FOR PUBLICATION'
LEGACY={'foundation':'0.4.2','a5CLI':'0.4.0','photo-enhance':'0.4.1','devtools-ui':'0.4.0'}
# Explicit compatibility mapping for signed target.1 policies only.
TARGET1_COHORT={key:'0.5.1' for key in LEGACY}


def decode(raw):
    def pairs(rows):
        result={}
        for key,value in rows:
            if key in result:raise ValueError('duplicate target-test JSON field')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=pairs)


def read_config(root=ROOT):
    root=Path(root).resolve(strict=True);file=root/'workbench/target-test.json'
    build=root/'dist/workbench-acceptance/build.json'
    marker=decode(build.read_bytes()).get('target_test_policy') if build.is_file() else None
    bfile=root/'workbench/phase-b-preview.json'
    bmarker=decode(build.read_bytes()).get('phase_b_policy') if build.is_file() else None
    if not file.exists() and marker is None:
        if bfile.exists() or bmarker is not None:raise ValueError('Phase B policy cannot be copied into an ordinary candidate')
        return None
    if marker is None or not file.exists():raise ValueError('signed target-test marker/config is missing; refusing mode downgrade')
    public=root/'workbench/release-public.pem'
    code="const c=require('crypto'),f=require('fs');try{const k=c.createPublicKey(f.readFileSync(process.argv[2]));if(k.asymmetricKeyType!=='ed25519'||!c.verify(null,f.readFileSync(process.argv[1]),k,f.readFileSync(process.argv[3])))process.exit(2);}catch{process.exit(2);}"
    for source in (file,build):
        signature=source.with_name(source.name+'.sig')
        for path in (source,signature,public):
            if path.is_symlink() or not path.is_file() or path.stat().st_size>65536:raise ValueError('indirect or oversized target-test policy')
        result=subprocess.run(['node','-e',code,str(source),str(public),str(signature)],capture_output=True)
        if result.returncode:raise ValueError('target-test policy signature differs')
    raw=file.read_bytes();doc=decode(raw);expected=validate_release_policy(doc)
    if doc!=expected or marker!=doc:raise ValueError('target-test signed policies differ')
    if bfile.exists() or bmarker is not None:
        if not bfile.is_file() or bfile.is_symlink() or bmarker is None or bfile.stat().st_size>16384:raise ValueError('Phase B signed policy/marker is missing')
        signature=bfile.with_name(bfile.name+'.sig')
        if signature.is_symlink() or not signature.is_file() or signature.stat().st_size!=64:raise ValueError('Phase B signature is missing')
        checked=subprocess.run(['node','-e',code,str(bfile),str(public),str(signature)],capture_output=True)
        if checked.returncode:raise ValueError('Phase B signature differs')
        phase_b=validate_phase_b_policy(decode(bfile.read_bytes()))
        if phase_b!=bmarker or phase_b['version']!=doc['version'] or phase_b['cohort']!=doc.get('cohort'):raise ValueError('Phase B policies do not match this test candidate')
    return doc,hashlib.sha256(raw).hexdigest()


def cohort_for(policy):
    """Resolve a validated policy, never a missing-cohort version fallback."""
    config=validate_release_policy(policy)
    if config['version'].endswith('-target.1'):
        return dict(TARGET1_COHORT)
    return dict(config['cohort'])


def confirmation_for(cohort):
    supported = [{key: version for key in LEGACY} for version in ('0.5.1','0.5.2')]
    supported.append({key: ('0.5.3' if key=='foundation' else '0.5.2') for key in LEGACY})
    if not isinstance(cohort,dict) or cohort not in supported:
        raise ValueError('explicit complete target-test cohort is required')
    return 'TEST-'+cohort['foundation']+'-OFF'


def validate_device_info(info,camera,cohort):
    confirmation_for(cohort)
    if info.get('camera_id')!=camera or info.get('root_adb') is not True or info.get('profile')!='ac204-b4deabe-5.15.123-ab602':raise ValueError('experimental camera identity/profile/Root differs')
    if info.get('installed') not in (LEGACY,cohort):raise ValueError('camera must have the complete M6 rollback or candidate cohort: '+json.dumps(cohort,sort_keys=True))
    if info.get('pending') is not False:raise ValueError('pending transaction: inspect receipts before retrying migration')
    if info.get('native_registered')!=0 or info.get('native_service_present') is not False or info.get('adapters_enabled') is not False:raise ValueError('Phase A requires all native/SDK execution and adapters disabled')
    return info


def validate_receipt(file,config_sha,camera,parent_pid,*,cohort,now=None,max_age=120):
    confirmation=confirmation_for(cohort)
    file=Path(file).absolute()
    info=file.lstat()
    if file.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or info.st_size>16384:
        raise ValueError('operator confirmation must be a private regular file')
    doc=decode(file.read_bytes());fields={'schema','phase','camera_id','config_sha256','confirmation','backup_confirmed','launcher_pid','created_at','nonce','device'}
    if set(doc)!=fields or type(doc.get('schema')) is not int or doc['schema']!=1:raise ValueError('invalid operator confirmation schema')
    if doc['phase']!=TARGET_PHASE or doc['camera_id']!=camera or doc['config_sha256']!=config_sha or doc['confirmation']!=confirmation or doc['backup_confirmed'] is not True:raise ValueError('operator confirmation does not match this target-test session')
    if type(doc['launcher_pid']) is not int or doc['launcher_pid']!=parent_pid:raise ValueError('target-test must be launched by the confirmed operator entry')
    age=(time.time() if now is None else now)-doc['created_at'] if type(doc['created_at']) is int else -1
    if not 0<=age<=max_age:raise ValueError('operator confirmation expired')
    if not isinstance(doc['nonce'],str) or not re.fullmatch('[a-f0-9]{32}',doc['nonce']):raise ValueError('invalid operator confirmation nonce')
    validate_device_info(doc['device'],camera,cohort)
    return doc


def phase_a_request(action,request,cohort):
    confirmation_for(cohort)
    if action=='state' or action=='recover':return
    if action=='import':return  # Actual archive id/version verified before cache writes.
    if action not in ('plan','apply'):raise ValueError('Phase A permits only four-package migration/rollback; native, engineering and preparation are disabled')
    if request.get('action') not in ('install','rollback') or not isinstance(request.get('packages'),list) or len(request['packages'])!=4 or set(request['packages'])!=set(cohort):
        raise ValueError('Phase A requires the complete four-package cohort; no native, partial install or uninstall')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--receipt',type=Path);parser.add_argument('--camera');parser.add_argument('--parent-pid',type=int)
    args=parser.parse_args();loaded=read_config(args.root)
    if loaded is None:raise ValueError('signed target-test policy is missing')
    if args.camera:
        if not re.fullmatch('[A-F0-9]{8}',args.camera) or args.receipt is None or args.parent_pid is None:raise ValueError('explicit operator confirmation is required for target camera mode')
        validate_receipt(args.receipt,loaded[1],args.camera,args.parent_pid,cohort=cohort_for(loaded[0]))
    phase_b=args.root/'workbench/phase-b-preview.json'
    print(json.dumps({'ok':True,'policy':loaded[0],'sha256':loaded[1],'preview_policy':decode(phase_b.read_bytes()) if phase_b.is_file() else None},sort_keys=True))

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError,TypeError) as error:print(str(error),file=sys.stderr);raise SystemExit(2)
