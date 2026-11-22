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
from candidate_policy import validate_release_policy,TARGET_PHASE

BANNER='TARGET TEST / NOT FOR PUBLICATION'
CONFIRMATION='TEST-0.5.1-OFF'
LEGACY={'foundation':'0.4.2','a5CLI':'0.4.0','photo-enhance':'0.4.1','devtools-ui':'0.4.0'}
COHORT={key:'0.5.1' for key in LEGACY}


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
    if not file.exists() and marker is None:return None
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
    return doc,hashlib.sha256(raw).hexdigest()


def validate_device_info(info,camera):
    if info.get('camera_id')!=camera or info.get('root_adb') is not True or info.get('profile')!='ac204-b4deabe-5.15.123-ab602':raise ValueError('experimental camera identity/profile/Root differs')
    if info.get('installed') not in (LEGACY,COHORT):raise ValueError('camera does not have the complete expected 0.4 or 0.5.1 cohort')
    if info.get('pending') is not False:raise ValueError('pending transaction: inspect receipts before retrying migration')
    if info.get('native_registered')!=0 or info.get('native_service_present') is not False or info.get('adapters_enabled') is not False:raise ValueError('Phase A requires all native/SDK execution and adapters disabled')
    return info


def validate_receipt(file,config_sha,camera,parent_pid,now=None,max_age=120):
    file=Path(file).absolute()
    info=file.lstat()
    if file.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or info.st_size>16384:
        raise ValueError('operator confirmation must be a private regular file')
    doc=decode(file.read_bytes());fields={'schema','phase','camera_id','config_sha256','confirmation','backup_confirmed','launcher_pid','created_at','nonce','device'}
    if set(doc)!=fields or type(doc.get('schema')) is not int or doc['schema']!=1:raise ValueError('invalid operator confirmation schema')
    if doc['phase']!=TARGET_PHASE or doc['camera_id']!=camera or doc['config_sha256']!=config_sha or doc['confirmation']!=CONFIRMATION or doc['backup_confirmed'] is not True:raise ValueError('operator confirmation does not match this target-test session')
    if type(doc['launcher_pid']) is not int or doc['launcher_pid']!=parent_pid:raise ValueError('target-test must be launched by the confirmed operator entry')
    age=(time.time() if now is None else now)-doc['created_at'] if type(doc['created_at']) is int else -1
    if not 0<=age<=max_age:raise ValueError('operator confirmation expired')
    if not isinstance(doc['nonce'],str) or not re.fullmatch('[a-f0-9]{32}',doc['nonce']):raise ValueError('invalid operator confirmation nonce')
    validate_device_info(doc['device'],camera)
    return doc


def phase_a_request(action,request):
    if action=='state' or action=='recover':return
    if action=='import':return  # Actual archive id/version verified before cache writes.
    if action not in ('plan','apply'):raise ValueError('Phase A permits only four-package migration/rollback; native, engineering and preparation are disabled')
    if request.get('action') not in ('install','rollback') or not isinstance(request.get('packages'),list) or len(request['packages'])!=4 or set(request['packages'])!=set(COHORT):
        raise ValueError('Phase A requires the complete four-package cohort; no native, partial install or uninstall')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--receipt',type=Path);parser.add_argument('--camera');parser.add_argument('--parent-pid',type=int)
    args=parser.parse_args();loaded=read_config(args.root)
    if loaded is None:raise ValueError('signed target-test policy is missing')
    if args.camera:
        if not re.fullmatch('[A-F0-9]{8}',args.camera) or args.receipt is None or args.parent_pid is None:raise ValueError('explicit operator confirmation is required for target camera mode')
        validate_receipt(args.receipt,loaded[1],args.camera,args.parent_pid)
    print(json.dumps({'ok':True,'policy':loaded[0],'sha256':loaded[1]},sort_keys=True))

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError,TypeError) as error:print(str(error),file=sys.stderr);raise SystemExit(2)
