"""Shared Workbench package catalog, plan and lifecycle bridge."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
sys.path.insert(0, str(ROOT/'foundation/host'))
sys.path.insert(0,str(ROOT/'foundation/sdk'))
sys.path.insert(0,str(ROOT/'foundation/runtime'))
from file_transaction import File, current, durable_write
from lifecycle import FixtureDevice, check_dependencies, read_state
from packages import LAYOUTS, PROFILE, json_bytes, load_archive
from device_host import DeviceHost
import capability_manifest as native
from native_device import NativeDevice, pem_key, digest
from capability_crypto import verify as native_verify


DEFAULTS=('foundation','a5CLI')
OPTIONAL=('photo-enhance','devtools-ui')


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metadata(path):
    manifest, _=load_archive(path)
    return {k:manifest[k] for k in ('id','version','requires','profile')}


def target_policy():
    marker=ROOT/'dist/workbench-acceptance/build.json'
    mode=(ROOT/'workbench/target-test.json').exists() or (marker.is_file() and json.loads(marker.read_bytes()).get('target_test_policy') is not None)
    if not mode:return None
    from target_gate import read_config
    return read_config(ROOT)


class Workbench:
    def __init__(self, bundles, imports, device, *, trusted_keys=(), host_fixture=False, host_policy=None):
        self.bundles=bundles
        self.imports=imports
        self.device=device
        self.target=target_policy()
        self.trusted_keys=tuple(Path(k) for k in trusted_keys);self.host_fixture=host_fixture;self.host_policy=host_policy
        imports.mkdir(mode=0o700,parents=True,exist_ok=True)

    def import_archive(self, filename, trusted_sha, signature):
        if checksum(filename)!=trusted_sha:
            raise ValueError('Archive changed after signature verification')
        if self.target:
            info=metadata(filename)
            from target_gate import cohort_for
            expected=cohort_for(self.target[0])
            if info['id'] not in OPTIONAL or info['version']!=expected.get(info['id']):raise ValueError('Phase A imports only the signed optional members of this candidate cohort')
        try:info=metadata(filename)
        except ValueError:
            return self.import_native(filename,trusted_sha,signature)
        if info['id'] not in OPTIONAL:
            raise ValueError('Only optional capability packages are imported here')
        decoded=base64.b64decode(signature,validate=True)
        if len(decoded)!=64:
            raise ValueError('Wrong Ed25519 signature length')
        destination=self.imports/(trusted_sha+'.tar.gz')
        durable_write(destination,File(filename.read_bytes(),0o600))
        durable_write(destination.with_suffix('.gz.sig'),File(decoded,0o600))
        durable_write(self.imports/(info['id']+'.json'),
                      File(json_bytes({**info,'sha256':trusted_sha}),0o600))
        return info

    def native_device(self):
        if self.target:raise ValueError('TARGET TEST Phase A forbids native/SDK execution and installation')
        if not isinstance(self.device,FixtureDevice):raise ValueError('SD3 native operations are offline only; camera acceptance is gated')
        return NativeDevice(self.device.root,host_fixture=self.host_fixture,host_policy=self.host_policy,
                            crypto_library=os.environ.get('A5_CRYPTO_LIBRARY'))

    def native_source(self,package):
        native.identifier(package)
        index=current(self.imports/('native-'+package+'.json'))
        if index is None:raise ValueError('import the native capability first')
        info=json.loads(index.data);sha=info['sha256']
        if not isinstance(sha,str) or len(sha)!=64 or any(c not in 'abcdef0123456789' for c in sha):raise ValueError('invalid native import digest')
        path=self.imports/(sha+'.tar.gz');signature=path.with_suffix('.gz.sig');key=path.with_suffix('.gz.pem')
        if checksum(path)!=sha:raise ValueError('native import changed')
        pem=pem_key(key.read_bytes())
        if not any(pem_key(k.read_bytes())==pem for k in self.trusted_keys):raise ValueError('native signing key is no longer trusted by this Workbench')
        entry,_=self.native_device().signed(path,signature,key)
        if entry['manifest']['id']!=package:raise ValueError('native import identity differs')
        return entry['manifest'],path,signature,key

    def native_available(self):
        output={}
        for marker in sorted(self.imports.glob('native-*.json')):
            package=marker.stem[len('native-'):]
            output[package]=self.native_source(package)[0]
        return output

    def import_native(self,filename,sha,signature):
        target=self.native_device();target.baseline()
        raw=filename.read_bytes();sig=base64.b64decode(signature,validate=True)
        approved=None
        for candidate in self.trusted_keys:
            pem=pem_key(candidate.read_bytes())
            try:native_verify(raw,sig,pem,target.crypto);approved=pem;break
            except ValueError:continue
        if approved is None:raise ValueError('native signature is not approved by an operator trust anchor')
        doc,_=native.archive_bytes(raw,self.host_fixture)
        dest=self.imports/(sha+'.tar.gz')
        for path,file in ((dest,File(raw,0o600)),(dest.with_suffix('.gz.sig'),File(sig,0o600)),(dest.with_suffix('.gz.pem'),File(approved,0o600))):
            durable_write(path,file)
        durable_write(self.imports/('native-'+doc['id']+'.json'),File(json_bytes({'id':doc['id'],'sha256':sha,'key_sha256':digest(approved)}),0o600))
        return doc

    def native_state(self):
        if self.target:return {'supported':False,'installed':{},'available':{},'pending':False,'runtime':{},'error':'TARGET TEST Phase A: native/SDK disabled'}
        if not isinstance(self.device,FixtureDevice):return {'supported':False,'installed':{},'available':{},'pending':False,'error':'SD3 native operations are offline only'}
        target=self.native_device()
        supported=False;error=None
        try:target.baseline(recovery=True);supported=True
        except (ValueError,RuntimeError) as exc:error=str(exc)
        try:
            state=target.status();available=self.native_available()
        except (ValueError,RuntimeError,OSError) as exc:
            state={'installed':{},'pending':target.pending.exists(),'runtime':{},'trust':[]};available={};error=str(exc);supported=False
        return {**state,'supported':supported,'available':available,'error':error}

    def available(self):
        release=json.loads((self.bundles/'build.json').read_bytes())
        if release.get('protocol')!=2 or release.get('profile')!=PROFILE:
            raise ValueError('Default packages do not match the profile')
        output={}
        for filename,sha in release['artifacts'].items():
            if not any(filename.startswith(prefix) for prefix in ('a5-foundation-','a5CLI-')):
                continue
            path=self.bundles/filename
            if checksum(path)!=sha:
                raise ValueError('Default package digest differs')
            info=metadata(path)
            output[info['id']]=(info,path,sha)
        if set(output)!=set(DEFAULTS):
            raise ValueError('Both default packages are required')
        for key in OPTIONAL:
            index=current(self.imports/(key+'.json'))
            if index is None: continue
            info=json.loads(index.data)
            digest=info.get('sha256')
            if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
                raise ValueError('Imported package record is invalid')
            path=self.imports/(digest+'.tar.gz')
            if checksum(path)!=digest:
                raise ValueError('Imported package digest differs; import it again')
            info=metadata(path)
            if key!=info['id']:
                raise ValueError('Imported package identity differs')
            output[key]=(info,path,digest)
        return output

    def state(self):
        if isinstance(self.device,FixtureDevice):
            active=read_state(self.device.root)
            return {'installed':{k:v['version'] for k,v in active.items()},
                    'pending':self.device.pending.exists(),
                    'engineeringEnabled':'devtools-ui' in active and self.device.engineering()}
        return self.device.state()

    def plan(self, action, selected):
        if self.target:
            from target_gate import phase_a_request,cohort_for
            phase_a_request('plan',{'action':action,'packages':selected},cohort_for(self.target[0]))
        if isinstance(selected,list) and len(selected)==1 and isinstance(selected[0],str) and selected[0] not in LAYOUTS:
            package=selected[0];target=self.native_device()
            if action=='install':
                _,path,signature,key=self.native_source(package)
                detail,_=target.plan(action,package,path,signature,key)
            else:detail,_=target.plan(action,package)
            return detail,()
        if (not isinstance(selected,list) or not selected or len(selected)!=len(set(selected)) or
                any(x not in LAYOUTS for x in selected)):
            raise ValueError('Select at least one known package')
        live=self.state()
        if live['pending']:
            if not isinstance(self.device,FixtureDevice):
                cached=self.available()
                staging=tuple(cached[k][1] for k in selected if k in cached) if action=='install' else ()
                gate=self.device.storage_plan(action,staging,selected,before=live['installed'])
                raise RuntimeError(self.device._storage_error(gate))
            raise RuntimeError('An interrupted operation needs recovery')
        baseline=live['installed']
        proposed=dict(baseline)
        available=self.available()
        selected=list(selected)
        if action=='install':
            if any(key not in available for key in selected):
                raise ValueError('Import the selected package first')
            proposed.update({key:available[key][0]['version'] for key in selected})
            def number(v):return tuple(map(int,v.split('.')))
            foundation=number(proposed.get('foundation','0.0.0'))
            needs05=any(key!='foundation' and number(proposed[key])>=(0,5,0) for key in selected)
            minimum=(0,5,2) if any(key!='foundation' and number(proposed[key])>=(0,5,2) for key in selected) else (0,5,1) if any(key!='foundation' and number(proposed[key])>=(0,5,1) for key in selected) else (0,5,0) if needs05 else (0,4,2) if 'devtools-ui' in proposed else (0,4,1) if 'photo-enhance' in proposed else (0,4,0)
            if foundation<minimum:
                if 'foundation' not in selected:selected.insert(0,'foundation')
                proposed['foundation']=available['foundation'][0]['version'];foundation=number(proposed['foundation'])
            if (0,5,0)<=foundation<(0,6,0):
                for key in tuple(proposed):
                    if key=='foundation' or number(proposed[key])>=(0,5,0):continue
                    if key not in available or number(available[key][0]['version'])<(0,5,0):
                        raise ValueError('Import '+key+' 0.5.0 or newer before upgrading Foundation')
                    if key not in selected:selected.append(key)
                    proposed[key]=available[key][0]['version']
            if 'devtools-ui' in proposed and 'photo-enhance' in proposed and number(proposed['photo-enhance'])<(0,4,1):
                if 'photo-enhance' not in available:raise ValueError('Import photo-enhance 0.4.1 or newer before adding devtools-ui to this camera')
                if 'photo-enhance' not in selected:selected.append('photo-enhance')
                proposed['photo-enhance']=available['photo-enhance'][0]['version']
        elif action=='rollback':
            rollback = self.device.rollback_plan(selected)
            if rollback['before'] != baseline:
                raise RuntimeError('Installed versions changed; review rollback again')
            proposed = rollback['after']
        elif action=='uninstall':
            if any(key not in proposed for key in selected):
                raise ValueError('The selected package is not installed')
            for key in selected:
                proposed.pop(key)
        else:
            raise ValueError('Unsupported package action')
        if action=='uninstall' and 'foundation' in selected and proposed:
            raise ValueError('请先卸载仍依赖 Foundation 的能力包，或把它们纳入同一次卸载。')
        check_dependencies({key:{'version':value} for key,value in proposed.items()})
        fingerprints={key:available[key][2] for key in selected} if action=='install' else {}
        details={'action':action,'packages':selected,'before':baseline,'after':proposed,'fingerprints':fingerprints}
        if action=='rollback':
            details['history']=rollback['history']
        if self.target:
            from target_gate import cohort_for,LEGACY
            expected=cohort_for(self.target[0]) if action=='install' else LEGACY
            if proposed!=expected:raise ValueError('Phase A '+action+' plan must produce the exact cohort: '+json.dumps(expected,sort_keys=True))
        archives=tuple(available[key][1] for key in selected) if action=='install' else ()
        if not isinstance(self.device,FixtureDevice):
            storage=self.device.storage_plan(action,archives,selected,before=live['installed'])
            details['storage']=storage
            if not storage['ok']:raise RuntimeError(self.device._storage_error(storage))
        token_details={k:v for k,v in details.items() if k!='storage'}
        if 'storage' in details:token_details['storage_required']={k:details['storage'][k] for k in ('required_bytes','required_inodes')}
        token=hashlib.sha256(json_bytes(token_details)).hexdigest()
        archives=tuple(available[key][1] for key in selected) if action=='install' else ()
        return {**details,'token':token},archives

    def apply(self, request):
        if self.target and not isinstance(self.device,FixtureDevice):
            from target_gate import validate_device_info,cohort_for
            validate_device_info(self.device.target_test_info(),self.device.camera,cohort=cohort_for(self.target[0]))
        plan,archives=self.plan(request['action'],request['packages'])
        if plan['token']!=request.get('token'):
            raise RuntimeError('Package plan changed; review and confirm again')
        if plan.get('domain')=='native':
            package=plan['packages'][0];target=self.native_device()
            if plan['action']=='install':
                _,path,signature,key=self.native_source(package)
                return target.change('install',package,path,signature,key,token=request['token'])
            return target.change(plan['action'],package,token=request['token'])
        if isinstance(self.device,FixtureDevice):
            return self.device.change(install=archives,
                remove=plan['packages'] if plan['action']=='uninstall' else (),
                rollback=plan['packages'] if plan['action']=='rollback' else (),
                expected_history=plan.get('history'), expected_versions=plan['before'])
        return self.device.operation(plan['action'],plan['before'],archives,plan['packages'],
                                     history=plan.get('history'))


def command(args):
    policy=target_policy()
    if policy and args.camera:
        from target_gate import validate_receipt,cohort_for
        if args.operator_confirmation is None:raise ValueError('TARGET TEST requires explicit operator confirmation')
        # The bridge must be a child of the confirmed Node session, whose
        # parent is the interactive launcher; no bare CLI camera shortcut.
        import subprocess
        launcher=int(subprocess.check_output(['ps','-o','ppid=','-p',str(os.getppid())],text=True).strip())
        if args.confirmation_parent!=launcher:raise ValueError('invalid target-test launcher process chain')
        validate_receipt(args.operator_confirmation,policy[1],args.camera.upper(),launcher,max_age=7200,cohort=cohort_for(policy[0]))
    if args.fixture:
        device=FixtureDevice(args.fixture)
    else:
        device=DeviceHost(args.camera)
    policy=target_policy()
    if policy and args.action not in ('state','plan','apply','import','recover'):raise ValueError('Phase A action is disabled')
    app=Workbench(args.bundles,args.imports,device,trusted_keys=args.trust_key,host_fixture=args.native_host_fixture,host_policy=args.native_policy)
    request=json.load(sys.stdin) if args.action in ('import','plan','apply','engineering','native-log') else {}
    if args.action=='state':
        return {'protocol':2,'profile':PROFILE,'mode':'fixture' if args.fixture else 'camera',**app.state(),
                'available':{k:v[0] for k,v in app.available().items()},'native':app.native_state()}
    if args.action=='import':
        return app.import_archive(Path(request['file']),request['sha256'],request['signature'])
    if args.action=='plan':
        return app.plan(request['action'],request['packages'])[0]
    if args.action=='apply':
        return app.apply(request)
    if args.action=='engineering':
        enabled=request.get('enabled')
        if type(enabled) is not bool:
            raise ValueError('Engineering state must be boolean')
        if args.fixture:
            return {'enabled':device.engineering(enabled)}
        return device.operation('engineering',app.state()['installed'],enabled=enabled)
    if args.action=='native-log':return app.native_device().log(request['id'])
    if args.action=='native-stop':app.native_device().controller.shutdown();return {'stopped':True}
    if args.action=='recover':
        if args.fixture and not app.target and app.native_device().pending.exists():return app.native_device().recover()
        return device.recover() if args.fixture else device.operation('recover',app.state()['installed'])
    raise ValueError('Unknown bridge action')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    target=parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--fixture',type=Path)
    target.add_argument('--camera')
    parser.add_argument('--bundles',type=Path,required=True)
    parser.add_argument('--imports',type=Path,required=True)
    parser.add_argument('--operator-confirmation',type=Path)
    parser.add_argument('--confirmation-parent',type=int)
    parser.add_argument('--trust-key',type=Path,action='append',default=[])
    parser.add_argument('--native-host-fixture',action='store_true')
    parser.add_argument('--native-policy',type=Path)
    parser.add_argument('action')
    try:
        result={'ok':True,'result':command(parser.parse_args())}
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as error:
        result={'ok':False,'error':str(error)}
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    return 0 if result['ok'] else 1


if __name__=='__main__':
    raise SystemExit(main())
