"""Shared Workbench package catalog, plan and lifecycle bridge."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
sys.path.insert(0, str(ROOT/'foundation/host'))
from file_transaction import File, current, durable_write
from lifecycle import FixtureDevice, check_dependencies, read_state
from packages import LAYOUTS, PROFILE, json_bytes, load_archive
from device_host import DeviceHost

DEFAULTS=('foundation','a5CLI')
OPTIONAL=('photo-enhance','devtools-ui')


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metadata(path):
    manifest, _=load_archive(path)
    return {k:manifest[k] for k in ('id','version','requires','profile')}


class Workbench:
    def __init__(self, bundles, imports, device):
        self.bundles=bundles
        self.imports=imports
        self.device=device
        imports.mkdir(mode=0o700,parents=True,exist_ok=True)

    def import_archive(self, filename, trusted_sha, signature):
        if checksum(filename)!=trusted_sha:
            raise ValueError('Archive changed after signature verification')
        info=metadata(filename)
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
        if (not isinstance(selected,list) or not selected or len(selected)!=len(set(selected)) or
                any(x not in LAYOUTS for x in selected)):
            raise ValueError('Select at least one known package')
        live=self.state()
        if live['pending']:
            raise RuntimeError('An interrupted operation needs recovery')
        baseline=live['installed']
        proposed=dict(baseline)
        available=self.available()
        selected=list(selected)
        if action=='install':
            if any(key not in available for key in selected):
                raise ValueError('Import the selected package first')
            proposed.update({key:available[key][0]['version'] for key in selected})
            foundation=tuple(map(int, proposed.get('foundation','0.0.0').split('.')))
            if ((any(key!='foundation' for key in selected) and 'foundation' not in proposed) or
                    ('devtools-ui' in proposed and foundation<(0,4,2))):
                if 'foundation' not in selected: selected.insert(0,'foundation')
                proposed['foundation']=available['foundation'][0]['version']
            if 'devtools-ui' in proposed and 'photo-enhance' in proposed and tuple(map(int,proposed['photo-enhance'].split('.')))<(0,4,1):
                if 'photo-enhance' not in available:
                    raise ValueError('Import photo-enhance 0.4.1 or newer before adding devtools-ui to this camera')
                if 'photo-enhance' not in selected: selected.append('photo-enhance')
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
        token=hashlib.sha256(json_bytes(details)).hexdigest()
        archives=tuple(available[key][1] for key in selected) if action=='install' else ()
        return {**details,'token':token},archives

    def apply(self, request):
        plan,archives=self.plan(request['action'],request['packages'])
        if plan['token']!=request.get('token'):
            raise RuntimeError('Package plan changed; review and confirm again')
        if isinstance(self.device,FixtureDevice):
            return self.device.change(install=archives,
                remove=plan['packages'] if plan['action']=='uninstall' else (),
                rollback=plan['packages'] if plan['action']=='rollback' else (),
                expected_history=plan.get('history'), expected_versions=plan['before'])
        return self.device.operation(plan['action'],plan['before'],archives,plan['packages'],
                                     history=plan.get('history'))


def command(args):
    if args.fixture:
        device=FixtureDevice(args.fixture)
    else:
        device=DeviceHost(args.camera)
    app=Workbench(args.bundles,args.imports,device)
    request=json.load(sys.stdin) if args.action in ('import','plan','apply','engineering') else {}
    if args.action=='state':
        return {'protocol':2,'profile':PROFILE,'mode':'fixture' if args.fixture else 'camera',**app.state(),
                'available':{k:v[0] for k,v in app.available().items()}}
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
    if args.action=='recover':
        return device.recover() if args.fixture else device.operation('recover',app.state()['installed'])
    raise ValueError('Unknown bridge action')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    target=parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--fixture',type=Path)
    target.add_argument('--camera')
    parser.add_argument('--bundles',type=Path,required=True)
    parser.add_argument('--imports',type=Path,required=True)
    parser.add_argument('action')
    try:
        result={'ok':True,'result':command(parser.parse_args())}
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as error:
        result={'ok':False,'error':str(error)}
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    return 0 if result['ok'] else 1


if __name__=='__main__':
    raise SystemExit(main())
