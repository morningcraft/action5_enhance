"""Host-side bridge for an explicitly selected camera over native USB ADB."""
import hashlib
import json
from pathlib import Path
import plistlib
import re
import secrets
import subprocess
import tempfile
import time

from adb_transport import adb, run, shell
from packages import BASE, PROFILE

STAGE = '/data/local/a5-workbench-protocol2'
ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ('camera_lifecycle.py','file_transaction.py','lifecycle.py','packages.py',
           'device_services.py','workbench_device.py','warm_reload.py')


class DeviceHost:
    def __init__(self, camera):
        if not re.fullmatch(r'[A-Fa-f0-9]{8}', camera):
            raise ValueError('Specify the eight-character camera identifier')
        self.camera = camera.upper()
        self.profile = json.loads((ROOT/'foundation/runtime/profile.json').read_bytes())

    def transport(self):
        if 'usb_backend: NATIVE' not in run(['adb','server-status']).decode():
            raise RuntimeError('ADB native USB backend is required')
        try:
            tree = plistlib.loads(run(['/usr/sbin/ioreg','-a','-p','IOUSB','-r','-c','IOUSBHostDevice','-d1']))
        except plistlib.InvalidFileException as error:
            raise RuntimeError('Waiting for the selected USB camera') from error
        matches = [n for n in tree if n.get('USB Product Name') == 'OsmoAction5pro_SN:'+self.camera
                   and n.get('idVendor')==11427 and n.get('idProduct')==37]
        if len(matches)!=1:
            raise RuntimeError('Selected camera is missing or ambiguous')
        location = matches[0]['locationID']
        found = []
        for line in run(['adb','devices','-l']).decode().splitlines():
            fields=line.split()
            if (fields[1:2]==['device'] and 'product:'+self.profile['model'] in fields and
                    ({f'usb:{location}',f'usb:{location}X'} & set(fields))):
                found += [x.split(':')[1] for x in fields if re.fullmatch(r'transport_id:[1-9]\d*',x)]
        if len(found)!=1:
            raise RuntimeError('Selected camera has no unique ADB transport')
        return found[0]

    def state(self):
        transport=self.transport()
        value=shell(transport,'/usr/bin/python3','-B','-c',
            '''import json,os,sys
from pathlib import Path
base=Path(sys.argv[1]); state=base/'active-packages.json'
if os.geteuid()!=0: raise RuntimeError("Root ADB is required")
data=json.loads(state.read_bytes()) if state.is_file() else {}
if data and (data.get("protocol"),data.get("profile"))!=(2,sys.argv[2]):
    raise RuntimeError("Unsupported installed package state")
if not data and (base/'installed.enabled').exists():
    raise RuntimeError("Earlier extension detected; package review requires a clean protocol 2 target")
prefs=base/'devtools-ui/show-engineering-ui'
print(json.dumps({"installed":{k:v["version"] for k,v in data.get("packages",{}).items()},
                  "engineeringEnabled":prefs.is_file() and not prefs.is_symlink() and prefs.read_bytes()==b"1\\n",
                  "pending":(Path(sys.argv[3])/"journal/pending").exists(),
                  "kernel":os.uname().release,"architecture":os.uname().machine}))''',
            '/'+BASE, PROFILE, STAGE)
        result=json.loads(value)
        if result.pop('kernel')!=self.profile['kernel'] or result.pop('architecture')!=self.profile['architecture']:
            raise RuntimeError('Unsupported camera firmware profile')
        return result

    def target_test_info(self):
        """Read only the explicitly matched experiment target after operator consent."""
        state=self.state();transport=self.transport()
        value=shell(transport,'/usr/bin/python3','-B','-c',
            """import json,os,sys,hashlib
from pathlib import Path
base=Path(sys.argv[1]);active=base/'active-packages.json';run=Path('/run/a5-2x')
if active.is_symlink() or active.stat().st_uid!=0 or (active.stat().st_mode&0o777)!=0o600:raise RuntimeError('unowned package state')
ledger=json.loads(active.read_bytes());packages=ledger.get('packages',{})
health=run/'foundation-status.json'
if health.is_symlink() or not health.is_file():raise RuntimeError('Foundation health snapshot is missing')
boot=json.loads(health.read_bytes());versions={k:v['version'] for k,v in packages.items()}
if boot!={'protocol':2,'ready':True,'packages':versions}:raise RuntimeError('Foundation is not healthy')
for package in packages.values():
 for row in package['files']:
  name=Path(row['path'])
  if name.is_absolute() or '..' in name.parts or not (name.is_relative_to('data/local/a5-2x') or name.is_relative_to('usr/lib/systemd/system')):raise RuntimeError('invalid package ownership')
  file=Path('/')/name
  if file.resolve()!=file or not file.is_file() or file.stat().st_uid!=0 or (file.stat().st_mode&0o777)!=row['mode']:raise RuntimeError('installed file metadata differs')
  if hashlib.sha256(file.read_bytes()).hexdigest()!=row['sha256']:raise RuntimeError('installed file checksum differs')
native=base/'native-capabilities.json';registered=0
if native.exists():
 if native.is_symlink() or (native.stat().st_mode&0o777)!=0o600:raise RuntimeError('unsafe native ledger')
 registered=len(json.loads(native.read_bytes()).get('packages',{}))
print(json.dumps({'native_registered':registered,'native_service_present':(run/'sdk/control.sock').exists() or (run/'sdk/native.sock').exists(),'adapters_enabled':(run/'sdk/adapters.enabled').exists()}))""",'/'+BASE,timeout=25)
        return {**state,**json.loads(value),'camera_id':self.camera,'profile':self.profile['id'],
                'model':self.profile['model'],'kernel':self.profile['kernel'],
                'architecture':self.profile['architecture'],'root_adb':True}

    def rollback_plan(self, packages):
        return self.operation('rollback-plan', self.state()['installed'], packages=packages)

    def operation(self, action, expected, archives=(), packages=(), enabled=None, history=None):
        before=self.state()
        if before['installed']!=expected:
            raise RuntimeError('Installed versions changed; refresh the package plan')
        transport=self.transport()
        token=secrets.token_hex(8)
        stage=f'{STAGE}/run-{token}'
        script=('import sys; from pathlib import Path; a=Path(sys.argv[1]); b=Path(sys.argv[2]); '
                'a.mkdir(mode=0o700, exist_ok=True); '
                'assert a.resolve()==a and a.stat().st_uid==0 and (a.stat().st_mode&0o777)==0o700; '
                'b.mkdir(mode=0o700)')
        shell(transport,'/usr/bin/python3','-B','-c',script,STAGE,stage)
        with tempfile.TemporaryDirectory(prefix='a5-workbench-') as directory:
            request=Path(directory)/'request.json'
            request.write_text(json.dumps({'action':action,'expected':expected,'packages':list(packages),'enabled':enabled,'history':history}))
            files={name: ROOT/'foundation/host'/name for name in SUPPORT}
            files.update({'target-profile.json': ROOT/'foundation/runtime/profile.json', 'request.json':request,
                          'warm_launch.py':ROOT/'workbench/runtime/warm_launch.py',
                          'liba5_warm_reload.so':ROOT/'workbench/runtime/liba5_warm_reload.so'})
            files.update({f'package-{i}.tar.gz': file for i,file in enumerate(archives)})
            for name,local in files.items():
                remote=f'{stage}/{name}'
                adb(transport,'push',str(local),remote,timeout=20)
                if shell(transport,'sha256sum',remote).split()[0]!=hashlib.sha256(local.read_bytes()).hexdigest():
                    raise RuntimeError('Staged file digest differs')
        try:
            shell(transport,'systemd-run','--no-block','--collect',f'--unit=a5-workbench-{token}',
                  '--property=RuntimeMaxSec=180s','/usr/bin/python3','-B',stage+'/workbench_device.py')
        except (RuntimeError, subprocess.TimeoutExpired):
            # The device service can outlive the USB shell. Await its one receipt.
            pass
        deadline=time.monotonic()+190
        while time.monotonic()<deadline:
            try:
                current=self.transport()
                receipt=json.loads(shell(current,'cat',stage+'/receipt.json',timeout=6))
            except (RuntimeError,ValueError,subprocess.TimeoutExpired):
                time.sleep(1.5)
                continue
            if not receipt['ok']:
                raise RuntimeError(receipt['error'])
            return receipt['result']
        raise RuntimeError('Camera receipt is pending. Check connection and package status before retrying.')
