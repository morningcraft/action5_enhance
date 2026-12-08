"""Supported native service adapter for package operations on an already-rooted camera."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

RUN=Path('/run/a5-2x')
SYSTEM=Path('/usr/lib/systemd/system')
NATIVE=('qmmf-server','dji_camera3','gui','sub_gui')
GUI_NAMES=('dji_gui_on_disp0','dji_gui_on_disp1')
AOD_NODES = tuple(Path(f'/sys/devices/platform/soc/soc:qcom,dsi-display-{panel}/ebi_display/display_aod_ctr')
                  for panel in ('primary', 'secondary'))
GUI_LOG = Path('/blackbox/gui/log/gui.log')
AOD_STATUS = re.compile(
    rb'^(\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\s+(\d+)\s+[^\n]+'
    rb'"GUI AOD Debug: update aod status LapseAodStatus", (true|false), '
    rb'"BatteryAodStatus", (true|false), "IdleAodStatus", (true|false), "LockAODStatus", (true|false)$')

AOD_BLOCKED='请先唤醒相机和前后屏，退出弹窗后重试。'
R=RUN
native=sys.modules[__name__]

def _start_ticks(pid):
 try:return Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[19]
 except (FileNotFoundError,IndexError):return None
def service_generation():
 return {name:[(p,_start_ticks(p)) for p in subprocess.run(['pidof',name],capture_output=True,text=True).stdout.split()]
         for name in ('qmmf-server','dji_camera3','dji_gui_on_disp0','dji_gui_on_disp1')}
def sdk_idle_status():
 # Bounded, read-only status: normal photo5/capture0 or video1/record3.
 # No capture, recording, start, or snapshot API is present here.
 code="""import ctypes as C,json
l=C.CDLL('libdcam_camera_service_client.so')
for n,a in [('camera_manager_create',[C.c_void_p,C.c_void_p]),('camera_manager_connect_camera',[C.c_void_p,C.c_int,C.POINTER(C.c_void_p)]),('camera_get_mode_profile',[C.c_void_p,C.POINTER(C.c_int)]),('camera_get_record_state',[C.c_void_p,C.POINTER(C.c_int)]),('camera_get_capture_state',[C.c_void_p,C.POINTER(C.c_int)])]:
 f=getattr(l,n);f.argtypes=a;f.restype=C.c_int
cb=C.CFUNCTYPE(None,C.c_void_p)(lambda _:None);ctx=(C.c_uint64*2)(0,C.cast(cb,C.c_void_p).value);v=C.create_string_buffer(512);dev=C.c_void_p();out={'ok':False}
try:
 rc=l.camera_manager_create(ctx,v);m=C.c_void_p.from_buffer(v).value
 if rc or not m or l.camera_manager_connect_camera(m,0,C.byref(dev)):raise RuntimeError('connect')
 mode=C.c_int(-1);rc=l.camera_get_mode_profile(dev,C.byref(mode));state=C.c_int(-1)
 if rc or mode.value not in(1,5):raise RuntimeError('mode')
 rc=l.camera_get_record_state(dev,C.byref(state)) if mode.value==1 else l.camera_get_capture_state(dev,C.byref(state))
 out={'ok':rc==0 and state.value==(3 if mode.value==1 else 0),'mode':mode.value,'state':state.value,'rc':rc}
except BaseException as e:out['error']=str(e)
print(json.dumps(out),flush=True)"""
 try:return json.loads(subprocess.run(['/usr/bin/python3','-c',code],capture_output=True,text=True,timeout=3).stdout)
 except BaseException as e:return {'ok':False,'error':str(e)}
def preflight_idle():
 if (R/'pending.job').exists():raise RuntimeError('pending job present; defer without stopping services')
 before=service_generation();sdk=sdk_idle_status();after=service_generation()
 if before!=after:raise RuntimeError('service generation changed; defer without stopping services')
 if not sdk.get('ok'):raise RuntimeError('SDK is not normal idle; defer without stopping services')
 return {'generation':before,'sdk':sdk}
def current_boot_id():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()

def sdk_ready():
 code="""import ctypes as C,os
l=C.CDLL('libdcam_camera_service_client.so')
for n,a in [('camera_manager_create',[C.c_void_p,C.c_void_p]),('camera_manager_connect_camera',[C.c_void_p,C.c_int,C.POINTER(C.c_void_p)]),('camera_get_mode_profile',[C.c_void_p,C.POINTER(C.c_int)])]:
 f=getattr(l,n);f.argtypes=a;f.restype=C.c_int
cb=C.CFUNCTYPE(None,C.c_void_p)(lambda _:None);ctx=(C.c_uint64*2)(0,C.cast(cb,C.c_void_p).value);v=C.create_string_buffer(512);d=C.c_void_p();rc=l.camera_manager_create(ctx,v);m=C.c_void_p.from_buffer(v).value
if rc or not m or l.camera_manager_connect_camera(m,0,C.byref(d)):os._exit(1)
s=C.c_int(-1);rc=l.camera_get_mode_profile(d,C.byref(s));os._exit(0 if rc==0 and s.value in(1,5) else 1)
"""
 try:return subprocess.run(['/usr/bin/python3','-c',code],capture_output=True,timeout=3).returncode==0
 except subprocess.TimeoutExpired:return False

class ReloadDisplayBlocked(RuntimeError):
    def __init__(self):
        super().__init__(AOD_BLOCKED)


def panel_aod():
    result = []
    for node in AOD_NODES:
        try:
            value = node.read_bytes().strip()
        except OSError:
            value = b''
        result.append({b'AOD_Status :OFF': 'OFF', b'AOD_Status :ON': 'ON'}.get(value))
    return tuple(result)


def gui_aod(generation):
    """Latest original AOD state from each current GUI, never a previous boot's PID."""
    now = datetime.now()
    boot = now - timedelta(seconds=time.clock_gettime(time.CLOCK_BOOTTIME))
    ticks_per_second = os.sysconf('SC_CLK_TCK')
    starts = {}
    for name in GUI_NAMES:
        rows = generation.get(name, ())
        if len(rows) != 1 or not rows[0][1]:
            return {}
        pid, ticks = rows[0]
        starts[pid.encode()] = (name, boot + timedelta(seconds=int(ticks) / ticks_per_second))
    try:
        with GUI_LOG.open('rb') as log:
            log.seek(max(0, os.fstat(log.fileno()).st_size - 1024 * 1024))
            lines = log.read(1024 * 1024).splitlines()
    except OSError:
        return {}
    states = {}
    for line in reversed(lines):
        if b'IdleAodStatus' not in line:
            continue
        match = AOD_STATUS.fullmatch(line)
        if not match or match[2] not in starts:
            continue
        name, started = starts[match[2]]
        if name in states:
            continue
        try:
            stamp = datetime.strptime(f'{now.year}-{match[1].decode()}', '%Y-%m-%d %H:%M:%S.%f')
            if stamp > now + timedelta(seconds=1):
                stamp = stamp.replace(year=stamp.year - 1)
        except ValueError:
            continue
        if started <= stamp <= now + timedelta(seconds=1):
            states[name] = tuple(value == b'true' for value in match.groups()[2:])
    return states



def command(*args, timeout=18):
    outcome = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if outcome.returncode:
        raise RuntimeError(f'{args[0]} {args[1]} failed: {(outcome.stderr or outcome.stdout)[-400:]}')
    return outcome.stdout.strip()


def active(unit):
    return subprocess.run(['systemctl', 'is-active', '--quiet', unit], timeout=5).returncode == 0


def software_display_wake():
    """Fixed local-only wake used when the AOD gate sees a stale ON state.

    The panel AOD control node can remain ON while both GUIs are already
    showing liveview.  The Android host already performs this same write
    before a package transaction; keep it local, root-only, and bounded.
    """
    for node in AOD_NODES:
        try:
            node.write_bytes(b'OFF\n')
        except OSError:
            pass
    for backlight in Path('/sys/class/backlight').glob('*'):
        try:
            maximum = (backlight / 'max_brightness').read_text().strip()
            if maximum.isdigit() and int(maximum) > 0:
                (backlight / 'brightness').write_text(maximum + '\n')
            (backlight / 'bl_power').write_text('0\n')
        except OSError:
            pass


def prepare_idle_aod_exit(generation):
    panels, states = panel_aod(), gui_aod(generation)
    if panels == ('OFF', 'OFF') and not any(any(state) for state in states.values()):
        return
    if all(value is None for value in panels) and not states:
        return
    # The AOD sysfs node is not a reliable proxy for "screen off"; on the
    # current firmware it stays ON while both liveview pages are attached.
    # Try the same software wake the Android host uses, then re-check.
    software_display_wake()
    time.sleep(0.25)
    panels, states = panel_aod(), gui_aod(generation)
    if panels == ('OFF', 'OFF') and not any(any(state) for state in states.values()):
        return
    if all(value is None for value in panels) and not states:
        return
    raise ReloadDisplayBlocked()


def private_directory(directory, create=False):
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if (directory.resolve(strict=True) != directory or not stat.S_ISDIR(info.st_mode) or
            info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise RuntimeError(f'expected private owned directory: {directory}')


def readonly_system():
    return bool(os.statvfs(SYSTEM if SYSTEM.is_dir() else '/').f_flag & os.ST_RDONLY)


@contextmanager
def writable_system(meta):
    if meta['system_readonly'] and readonly_system():
        command('mount', '-o', 'remount,rw', '/')
    try:
        yield
    finally:
        if meta['system_readonly'] and not readonly_system():
            command('mount', '-o', 'remount,ro', '/')


def stop_services():
    private_directory(RUN, create=True)
    (RUN / 'maintenance').touch(mode=0o600)
    command('systemctl', 'stop', *reversed(NATIVE), timeout=22)
    if any(service_generation().values()):
        raise RuntimeError('an affected camera process did not stop')


def start_services(installed, zoom):
    if installed or zoom != '1':
        raise ValueError('unsupported native start mode')
    for name in ('enabled','camera-status.json','liveview-status.json'):
        (RUN / name).unlink(missing_ok=True)
    command('systemctl', 'daemon-reload')
    command('systemctl', 'start', 'qmmf-server')
    command('systemctl', 'start', 'dji_camera3')
    deadline=time.monotonic()+18
    while not sdk_ready():
        if time.monotonic()>deadline:
            raise RuntimeError('camera SDK did not become ready')
        time.sleep(.3)
    command('systemctl','start','gui','sub_gui',timeout=20)
    (RUN/'maintenance').unlink(missing_ok=True)
