"""Host-side bridge for an explicitly selected camera over native USB ADB."""
import hashlib
import json
from pathlib import Path
import plistlib
import re
import secrets
import subprocess
import time

from adb_transport import adb, run, shell
from file_transaction import File
from packages import BASE, PROFILE
from storage_gate import estimate_transaction, evaluate_storage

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
            # The USB location was already matched to the selected camera through
            # ioreg.  adb does not always re-advertise the product field after an
            # engineering reboot, so requiring product would make a healthy Root
            # camera look absent.  Match the selected USB location and require one
            # unambiguous ADB transport.
            if fields[1:2]==['device'] and ({f'usb:{location}',f'usb:{location}X'} & set(fields)):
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
vfs=os.statvfs('/data')
if min(vfs.f_frsize,vfs.f_blocks,vfs.f_bavail,vfs.f_favail)<0: raise RuntimeError("/data storage counters are unavailable")
data=json.loads(state.read_bytes()) if state.is_file() else {}
if data and (data.get("protocol"),data.get("profile"))!=(2,sys.argv[2]):
    raise RuntimeError("Unsupported installed package state")
if not data and (base/'installed.enabled').exists():
    raise RuntimeError("Earlier extension detected; package review requires a clean protocol 2 target")
owned_bytes=0
for pkg in data.get('packages',{}).values():
 for row in pkg.get('files',[]):
  name=Path(row['path'])
  if name.is_absolute() or '..' in name.parts:raise RuntimeError('invalid installed ownership')
  item=Path('/')/name
  if item.is_file() and not item.is_symlink():owned_bytes+=item.stat().st_size
recovery_temp=0
pending_dir=Path(sys.argv[3])/'journal/pending'
if pending_dir.exists() and not pending_dir.is_symlink():
 for snapshot in pending_dir.iterdir():
  if snapshot.is_file() and not snapshot.is_symlink() and snapshot.suffix in ('.before','.after'):recovery_temp=max(recovery_temp,snapshot.stat().st_size)
prefs=base/'devtools-ui/show-engineering-ui'
print(json.dumps({"installed":{k:v["version"] for k,v in data.get("packages",{}).items()},
                  "data_recovery_temp_bytes":recovery_temp,"data_installed_bytes":owned_bytes,"engineeringEnabled":prefs.is_file() and not prefs.is_symlink() and prefs.read_bytes()==b"1\\n",
                  "pending":(Path(sys.argv[3])/"journal/pending").exists(),
                  "data_total_bytes":vfs.f_frsize*vfs.f_blocks,"data_free_bytes":vfs.f_frsize*vfs.f_bavail,
                  "data_free_inodes":vfs.f_favail,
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
print(json.dumps({'native_registered':registered,'native_service_present':any(os.path.lexists(run/'sdk'/name) for name in ('control.sock','native.sock','preview-session.sock')),'adapters_enabled':any(os.path.lexists(run/'sdk'/name) for name in ('adapters.enabled','preview-session.enabled'))}))""",'/'+BASE,timeout=25)
        return {**state,**json.loads(value),'camera_id':self.camera,'profile':self.profile['id'],
                'model':self.profile['model'],'kernel':self.profile['kernel'],
                'architecture':self.profile['architecture'],'root_adb':True}

    def rollback_plan(self, packages):
        return self.operation('rollback-plan', self.state()['installed'], packages=packages)

    @staticmethod
    def _source(path, name):
        path=Path(path)
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f'Required staging source is missing or unsafe: {name}')
        return path

    def staged_files(self, action, expected, archives=(), packages=(), enabled=None, history=None):
        """Return only exact local inputs which operation() may stage."""
        request=File(json.dumps({'action':action,'expected':expected,'packages':list(packages),
                                 'enabled':enabled,'history':history},sort_keys=True).encode(),0o600)
        files={name:self._source(ROOT/'foundation/host'/name,name) for name in SUPPORT}
        files.update({'target-profile.json':self._source(ROOT/'foundation/runtime/profile.json','target-profile.json'),
                      'request.json':request,
                      'warm_launch.py':self._source(ROOT/'workbench/runtime/warm_launch.py','warm_launch.py'),
                      'liba5_warm_reload.so':self._source(ROOT/'workbench/runtime/liba5_warm_reload.so','liba5_warm_reload.so')})
        files.update({f'package-{i}.tar.gz':self._source(Path(file),f'package-{i}.tar.gz') for i,file in enumerate(archives)})
        return files

    def storage_plan(self, action, archives=(), packages=(), before=None, enabled=None, history=None, *, recovery=False):
        """Read /data once and produce a fail-closed plan before remote staging."""
        state=self.state()
        expected=state['installed'] if before is None else before
        if state['installed']!=expected:raise RuntimeError('Installed versions changed during storage planning')
        files=self.staged_files(action,expected,archives,packages,enabled,history)
        budget=estimate_transaction(files,archives,installed_bytes=state.get('data_installed_bytes',0),recovery=recovery,recovery_temp_bytes=state.get('data_recovery_temp_bytes',0))
        gate=evaluate_storage(state,budget['estimated_staging_bytes'],state['pending'],
                              budget['estimated_staging_files'],recovery=recovery)
        return {**gate,'storage':{key:state[key] for key in ('data_total_bytes','data_free_bytes','data_free_inodes')},
                'budget':budget}

    @staticmethod
    def _storage_error(plan):
        return ('Insufficient safe /data staging capacity: free={free_bytes} required={required_bytes} '
                'inodes={free_inodes}/{required_inodes} pending={pending}. '
                'First execute Workbench recover, or have the operator clean only project-owned staging.').format(**plan)

    def operation(self, action, expected, archives=(), packages=(), enabled=None, history=None):
        before=self.state()
        if before['installed']!=expected:
            raise RuntimeError('Installed versions changed; refresh the package plan')
        recovery=action=='recover'
        files=self.staged_files(action,expected,archives,packages,enabled,history)
        budget=estimate_transaction(files,archives,installed_bytes=before.get('data_installed_bytes',0),recovery=recovery,recovery_temp_bytes=before.get('data_recovery_temp_bytes',0))
        gate=evaluate_storage(before,budget['estimated_staging_bytes'],before['pending'],
                              budget['estimated_staging_files'],recovery=recovery)
        if not gate['ok']:
            raise RuntimeError(self._storage_error(gate))
        transport=self.transport()
        token=secrets.token_hex(8)
        stage=f'{STAGE}/run-{token}'
        script=('import sys; from pathlib import Path; a=Path(sys.argv[1]); b=Path(sys.argv[2]); '
                'a.mkdir(mode=0o700, exist_ok=True); '
                'assert a.resolve()==a and a.stat().st_uid==0 and (a.stat().st_mode&0o777)==0o700; '
                'b.mkdir(mode=0o700)')
        shell(transport,'/usr/bin/python3','-B','-c',script,STAGE,stage)
        stage_files={**files,**{f'package-{i}.tar.gz':self._source(file,f'package-{i}.tar.gz') for i,file in enumerate(archives)}}
        for name,local in stage_files.items():
            remote=f'{stage}/{name}'
            if isinstance(local,File):
                # adb accepts stdin only for shell, so use a private named
                # temporary input for this one host-generated request file.
                import tempfile
                with tempfile.TemporaryDirectory(prefix='a5-workbench-') as directory:
                    source=Path(directory)/name;source.write_bytes(local.data)
                    adb(transport,'push',str(source),remote,timeout=20)
                digest=hashlib.sha256(local.data).hexdigest()
            else:
                adb(transport,'push',str(local),remote,timeout=20)
                digest=hashlib.sha256(local.read_bytes()).hexdigest()
            if shell(transport,'sha256sum',remote).split()[0]!=digest:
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
