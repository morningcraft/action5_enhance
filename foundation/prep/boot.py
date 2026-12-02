"""Bounded, identity-pinned boot verification and missing-extension recovery.

Importing this module does not enumerate USB or invoke ADB. Callers supply
observations and a shell adapter, so the same checks run against offline tests.
"""
from contextlib import contextmanager
import json
import re
import signal
import threading
import subprocess
import time

import usb_devices as usb

SERVICES = ('gui.service', 'sub_gui.service', 'qmmf-server.service', 'dji_camera3.service')
DROPINS = tuple('/usr/lib/systemd/system/' + name + '.d/91-a5-foundation.conf'
                for name in SERVICES)
OWNED_UNITS = ('/usr/lib/systemd/system/a5-foundation.service',
               '/usr/lib/systemd/system/a5-photo-watch.service')
LAUNCH = '/data/local/a5-2x/foundation/launch.sh'
BASE = '/data/local/a5-2x'

SNAPSHOT_SCRIPT = r'''
import hashlib,json,os,stat,subprocess
from pathlib import Path
services=('gui.service','sub_gui.service','qmmf-server.service','dji_camera3.service')
paths=['/usr/lib/systemd/system/'+n+'.d/91-a5-foundation.conf' for n in services]
paths+=['/usr/lib/systemd/system/a5-foundation.service','/usr/lib/systemd/system/a5-photo-watch.service']
files={}
for name in paths:
 p=Path(name)
 if not os.path.lexists(name):continue
 st=p.lstat()
 regular=stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_size<=65536
 data=p.read_bytes() if regular else b''
 files[name]={'regular':regular,'sha256':hashlib.sha256(data).hexdigest() if regular else None,'references_launch':b'/data/local/a5-2x/foundation/launch.sh' in data}
status={}
for name in services:
 r=subprocess.run(['systemctl','show','--no-pager','-p','ActiveState','-p','SubState','-p','MainPID',name],capture_output=True,text=True,timeout=3)
 if r.returncode:raise RuntimeError('service state unavailable: '+name)
 status[name]=dict(line.split('=',1) for line in r.stdout.splitlines() if '=' in line)
repair_pending=False
pointer=Path('/data/local/a5-prep-repair/active.json')
if pointer.is_file() and not pointer.is_symlink() and pointer.stat().st_uid==0 and pointer.stat().st_size<=16384:
 repair_pending=json.loads(pointer.read_text()).get('phase') in ('prepared','repairing','failed')
launch=Path('/data/local/a5-2x/foundation/launch.sh')
print(json.dumps({'uid':os.geteuid(),'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'cmdline':Path('/proc/cmdline').read_text().strip(),'services':status,'launch_exists':launch.is_file(),'base_exists':Path('/data/local/a5-2x').exists(),'ledger_exists':Path('/data/local/a5-2x/active-packages.json').is_file(),'repair_pending':repair_pending,'files':files}))
'''

REPAIR_SCRIPT = r'''
import hashlib
import json
import os
import stat
import subprocess
import uuid
from pathlib import Path

services = ('gui.service', 'sub_gui.service', 'qmmf-server.service', 'dji_camera3.service')
paths = [Path('/usr/lib/systemd/system') / (name + '.d') / '91-a5-foundation.conf'
         for name in services]
paths += [Path('/usr/lib/systemd/system/a5-foundation.service'),
          Path('/usr/lib/systemd/system/a5-photo-watch.service')]
if os.geteuid() != 0:
    raise RuntimeError('Root ADB required')
if Path('/data/local/a5-2x/foundation/launch.sh').is_file():
    raise RuntimeError('Extension launcher exists; refusing native repair')

base = Path('/data/local/a5-prep-repair')
for parent in (Path('/data'), Path('/data/local'), base):
    if os.path.lexists(parent) and (parent.is_symlink() or parent.stat().st_uid != 0):
        raise RuntimeError('unsafe backup directory')
base.mkdir(mode=0o700, exist_ok=True)
active = base / 'active.json'

def read_owned(path, limit=65536):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_size > limit:
        raise RuntimeError('unsafe repair file: ' + str(path))
    return path.read_bytes()

def save_json(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w') as output:
        os.chmod(temporary, 0o600)
        output.write(json.dumps(data, sort_keys=True))
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)

# The active journal exists before the first service mutation. A later run
# can finish reload/start/remount even if every drop-in was already renamed.
resume = None
if os.path.lexists(active):
    pointer = json.loads(read_owned(active, 16384))
    folder_name = pointer.get('folder', '')
    if not isinstance(folder_name, str) or len(folder_name) != 32 or any(c not in '0123456789abcdef' for c in folder_name):
        raise RuntimeError('invalid repair backup location')
    if pointer.get('phase') != 'complete':
        backup = base / folder_name
        if backup.is_symlink() or backup.stat().st_uid != 0:
            raise RuntimeError('unsafe repair backup')
        resume = json.loads(read_owned(backup / 'repair.json'))

if resume is None:
    chosen = []
    for source in paths:
        disabled = source.with_name(source.name + '.a5-prep-disabled')
        if not os.path.lexists(source):
            continue
        data = read_owned(source)
        if b'/data/local/a5-2x/' not in data:
            raise RuntimeError('unrecognized owned service content: ' + str(source))
        if os.path.lexists(disabled):
            raise RuntimeError('disabled backup already exists: ' + str(disabled))
        chosen.append((source, data, source.stat().st_mode & 0o777))
    if not any(source.name == '91-a5-foundation.conf' for source, _, _ in chosen):
        raise RuntimeError('No orphan Foundation drop-in to repair')
    backup = base / uuid.uuid4().hex
    backup.mkdir(mode=0o700)
    receipt = {'backup': str(backup), 'files': {}, 'disabled': [], 'started': [],
               'errors': [], 'root_readonly_restored': False}
    for index, (source, data, mode) in enumerate(chosen):
        destination = backup / (str(index) + '-' + source.name)
        with destination.open('xb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(destination, mode)
        if destination.read_bytes() != data:
            raise RuntimeError('backup mismatch')
        receipt['files'][str(source)] = {'backup': str(destination),
                                         'sha256': hashlib.sha256(data).hexdigest(), 'mode': mode}
else:
    receipt = resume
    receipt['resumed'] = True
    receipt.pop('error', None)
    receipt['started'] = []
    receipt['root_readonly_restored'] = False
    expected_paths = {str(path) for path in paths}
    if not receipt.get('files') or not set(receipt['files']).issubset(expected_paths):
        raise RuntimeError('unexpected repair file allowlist')

for name, recorded in receipt['files'].items():
    source = next(path for path in paths if str(path) == name)
    disabled = source.with_name(source.name + '.a5-prep-disabled')
    saved = Path(recorded['backup'])
    if saved.parent != backup or saved.is_symlink():
        raise RuntimeError('repair backup escaped its journal')
    data = read_owned(saved)
    if hashlib.sha256(data).hexdigest() != recorded['sha256'] or b'/data/local/a5-2x/' not in data:
        raise RuntimeError('repair backup digest mismatch')
    available = [path for path in (source, disabled) if os.path.lexists(path)]
    if len(available) != 1 or read_owned(available[0]) != data:
        raise RuntimeError('service content changed since repair backup')

phase = 'prepared'
def save():
    save_json(backup / 'repair.json', receipt)
    save_json(active, {'schema': 1, 'folder': backup.name, 'phase': phase})

def run(args, required=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=8)
    if required and result.returncode:
        raise RuntimeError(' '.join(args) + ': ' + result.stderr[-200:])
    return result

save()
try:
    run(['mount', '-o', 'remount,rw', '/'])
    phase = 'repairing'
    save()
    for name in ('a5-photo-watch.service', 'a5-foundation.service'):
        for operation in ('stop', 'disable'):
            result = run(['systemctl', operation, name], required=False)
            if result.returncode:
                receipt['errors'].append({'action': operation, 'unit': name,
                                          'detail': result.stderr[-200:]})
    for name, recorded in receipt['files'].items():
        source = next(path for path in paths if str(path) == name)
        disabled = source.with_name(source.name + '.a5-prep-disabled')
        if os.path.lexists(source):
            if read_owned(source) != read_owned(Path(recorded['backup'])):
                raise RuntimeError('service changed before repair')
            source.rename(disabled)
        if name not in receipt['disabled']:
            receipt['disabled'].append(name)
        save()
    run(['systemctl', 'daemon-reload'])
    for name in ('servicemanager', 'init_display', 'leprop', 'dji_camera3', 'qmmf-server', 'gui', 'sub_gui'):
        result = run(['systemctl', 'start', name + '.service'], required=False)
        receipt['started'].append({'service': name, 'returncode': result.returncode,
                                   'detail': result.stderr[-200:]})
        if name + '.service' in services and result.returncode:
            raise RuntimeError('native service did not start: ' + name)
except Exception as error:
    receipt['error'] = str(error)
finally:
    try:
        result = run(['mount', '-o', 'remount,ro', '/'], required=False)
        receipt['root_readonly_restored'] = result.returncode == 0
        if result.returncode:
            receipt['error'] = receipt.get('error', '') + ' root remount ro failed: ' + result.stderr[-200:]
    except Exception as error:
        receipt['error'] = receipt.get('error', '') + ' root remount ro failed: ' + str(error)
    phase = 'complete' if receipt['root_readonly_restored'] and not receipt.get('error') else 'failed'
    save()
print(json.dumps(receipt))
'''


PYTHON_STDIN = '/usr/bin/python3 -B -'


def select_target(serial, inventory, adb_inventory, model):
    """Bind the ADB transport to the previously selected physical USB camera."""
    if not re.fullmatch(r'[0-9A-Fa-f]{8}', serial or ''):
        raise ValueError('a recorded eight-character camera identity is required')
    if inventory.get('mode') != 'ordinary':
        return None
    records = inventory.get('ordinary') or []
    if len(records) != 1 or (records[0].get('serial') or '').upper() != serial.upper():
        raise ValueError('normal USB camera differs from the preparation session')
    target = usb.require_root_adb(adb_inventory, model, expected_usb=records[0].get('location'))
    if not target:
        return None
    location = records[0].get('location')
    if location:
        numeric = str(int(str(location), 16))
        if target['usb'] not in (numeric, numeric + 'X', str(location), str(location) + 'X'):
            raise ValueError('ADB transport differs from the physical camera USB location')
    elif target['serial'].upper() != serial.upper():
        raise ValueError('physical USB location is missing and ADB serial cannot identify this camera')
    return target


def inspect(target, shell):
    identity = shell(target, 'id', timeout=4)
    if not re.search(r'\buid=0\(root\)', identity):
        raise ValueError('ADB is available but is not root')
    result = json.loads(shell(target, PYTHON_STDIN, input_text=SNAPSHOT_SCRIPT, timeout=18))
    if result.get('uid') != 0 or not result.get('boot_id'):
        raise ValueError('camera boot snapshot could not be verified')
    if not isinstance(result.get('services'), dict) or any(
            name not in result['services'] for name in SERVICES):
        raise ValueError('camera service snapshot is incomplete')
    return result


def data_guard(snapshot=None):
    if snapshot is None:
        return {'status': 'unknown', 'extensions_installed': None,
                'message': '无法读取已装扩展状态，默认保留当前 /data 与扩展配置。',
                'dropins': []}
    present = [name for name in DROPINS if name in snapshot.get('files', {})]
    installed = bool(snapshot.get('base_exists') or snapshot.get('ledger_exists') or present)
    return {'status': 'installed' if installed else 'clear',
            'extensions_installed': installed, 'dropins': present,
            'boot_id': snapshot.get('boot_id'),
            'message': '保留当前 /data 与扩展配置。' if installed else '默认保留相机 /data。'}


def healthy(snapshot):
    return all(snapshot['services'][name].get('ActiveState') == 'active'
               and snapshot['services'][name].get('SubState') == 'running'
               and str(snapshot['services'][name].get('MainPID', '0')).isdigit()
               and int(snapshot['services'][name]['MainPID']) > 0 for name in SERVICES)


def orphaned(snapshot):
    return not snapshot.get('launch_exists') and (snapshot.get('repair_pending') is True or any(
        snapshot.get('files', {}).get(name, {}).get('references_launch')
        for name in DROPINS))


def cmdline_valid(snapshot):
    """Whether the raw kernel argument vector proves the engineering route."""
    raw = snapshot.get('cmdline')
    if not isinstance(raw, str):
        return None
    expected = {'mp_state': 'engineering', 'androidboot.secure_debug': '1'}
    observed = {name: set() for name in expected}
    for field in raw.split():
        name, separator, value = field.partition('=')
        if separator and name in observed:
            observed[name].add(value)
    # A token set subset check would accept both engineering and production.
    # The boot proof is valid only when each required key occurs with exactly
    # its expected value (duplicate identical values are harmless).
    return all(observed[name] == {value} for name, value in expected.items())


def _result_snapshot(result, snapshot):
    result.update(snapshot=snapshot, root=snapshot.get('uid') == 0,
                  services=snapshot.get('services'), cmdline=snapshot.get('cmdline'),
                  cmdline_valid=cmdline_valid(snapshot))


class VerificationDeadline(TimeoutError):
    """The host boot-check deadline expired inside a blocking observation."""


@contextmanager
def verification_budget(seconds):
    """Bound blocking USB/ADB observations in the host CLI's main thread."""
    use_timer = (seconds > 0 and hasattr(signal, 'setitimer')
                 and threading.current_thread() is threading.main_thread())
    if not use_timer:
        yield
        return
    previous_timer = signal.getitimer(signal.ITIMER_REAL)
    if previous_timer[0] > 0:
        raise ValueError('another host deadline is active; retry boot verification')
    def expired(_signal, _frame):
        raise VerificationDeadline('boot verification reached its time limit')
    previous_handler = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)


def verify(serial, model, inventory, adb_inventory, shell, timeout=120,
           clock=time.monotonic, sleep=time.sleep, require_cmdline=False, stock=False):
    """Check the selected camera within a hard host deadline, without EDL writes.

    ``stock=True`` verifies a restored original boot through normal USB only;
    stock firmware intentionally has no ADB, so the Root-ADB path cannot apply.
    """
    if isinstance(timeout, bool) or not 0 <= timeout <= 120:
        raise ValueError('boot verification timeout must be 0–120 seconds')
    deadline = clock() + timeout
    result = {'status': 'pending', 'serial': serial, 'snapshot': None,
              'repair_available': False, 'root': None, 'services': None,
              'cmdline': None, 'cmdline_valid': None}

    def remaining():
        if timeout > 0 and clock() >= deadline:
            raise VerificationDeadline('boot verification reached its time limit')
        return max(0.05, deadline - clock()) if timeout > 0 else 18

    def bounded_shell(target, command, timeout=18, **kwargs):
        budget = min(timeout, remaining())
        output = shell(target, command, timeout=budget, **kwargs)
        remaining()
        return output

    try:
        with verification_budget(timeout):
            while True:
                try:
                    current_inventory = inventory()
                    remaining()
                    if stock:
                        mode = current_inventory.get('mode')
                        ordinary = current_inventory.get('ordinary') or []
                        matched = [row for row in ordinary
                                   if str(row.get('serial') or '').upper() == str(serial).upper()]
                        if mode == 'ordinary' and len(matched) == 1:
                            result.update(status='ok', root=False, services=None,
                                          message='原厂启动已确认（普通 USB，无 ADB）')
                            return result
                        if mode == 'qdl':
                            result.update(status='needs_replug', reason='qdl-900e',
                                          message='检测到 Qualcomm 900e/QDL 中间态；请断电长按电源 10–20 秒。')
                        elif mode == 'multiple':
                            result.update(status='needs_replug', reason='multiple',
                                          message='检测到多台相机；只保留目标相机。')
                        else:
                            result.update(status='needs_replug', reason='ordinary-adb',
                                          message='正在等待相机以普通 USB 启动；请重插数据线并选择仅充电。')
                        if timeout == 0:
                            break
                        remaining()
                        sleep(min(1, max(0, deadline - clock())))
                        continue
                    current_adb = adb_inventory()
                    remaining()
                    mode = current_inventory.get('mode')
                    if mode == 'qdl':
                        result.update(status='failed', reason='qdl-900e',
                                      message='检测到 Qualcomm 900e/QDL 中间态；请断电长按电源 10–20 秒。')
                        return result
                    target = select_target(serial, current_inventory, current_adb, model)
                    if target:
                        snapshot = inspect(target, bounded_shell)
                        remaining()
                        _result_snapshot(result, snapshot)
                        result.update(target=target,
                                      repair_available=orphaned(snapshot))
                        if require_cmdline and result['cmdline_valid'] is not True:
                            result.update(status='failed', reason='cmdline-mismatch', repair_available=False,
                                          message='Root ADB 已就绪，但内核 cmdline 未证明 engineering + secure_debug。')
                            return result
                        if healthy(snapshot) and not result['repair_available']:
                            result['status'] = 'ok'
                            return result
                        if result['repair_available']:
                            result.update(status='failed', reason='orphan-foundation-dropins',
                                          message='扩展启动文件缺失，旧服务配置仍在，可修复原厂启动。')
                            return result
                        result.update(reason='services-not-running', message='正在等待相机服务就绪。')
                except VerificationDeadline:
                    raise
                except (ValueError, usb.UsbError) as error:
                    message = str(error)
                    result.update(status='failed', reason='not-root' if 'not root' in message else 'identity-or-root',
                                  root=False if 'not root' in message else result['root'], message=message)
                    return result
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    result['message'] = str(error)
                if timeout == 0:
                    break
                remaining()
                sleep(min(1, max(0, deadline - clock())))
    except VerificationDeadline:
        pass
    result['status'] = 'failed' if result['snapshot'] else 'needs_replug'
    if not result['snapshot']:
        try:
            last_mode = current_inventory.get('mode')
        except UnboundLocalError:
            last_mode = None
        result.setdefault('reason', {'none': 'absent', 'ordinary': 'dji-normal-no-adb',
                                     'qdl': 'qdl-900e'}.get(last_mode, 'adb-unavailable'))
    else:
        result.setdefault('reason', 'services-not-running')
    if not result['snapshot']:
        result['message'] = ('相机还没有以普通 USB 启动；请重插数据线、开机并选择仅充电，再重新检测。'
                             if stock else
                             '请重插普通数据线，唤醒相机并选择仅充电，再重新检测启动；不会重复写入。')
    return result


def repair(serial, model, inventory, adb_inventory, shell, require_cmdline=False):
    """Disable only fixed, backed-up Foundation files when the launcher is gone."""
    target = select_target(serial, inventory(), adb_inventory(), model)
    if target is None:
        raise ValueError('Root ADB camera is required for native startup repair')
    before = inspect(target, shell)
    if require_cmdline and cmdline_valid(before) is not True:
        raise ValueError('native repair cannot correct an engineering cmdline mismatch')
    if not orphaned(before):
        raise ValueError('native repair needs missing launch.sh and orphan Foundation drop-ins')
    detail = json.loads(shell(target, PYTHON_STDIN, input_text=REPAIR_SCRIPT, timeout=160))
    result = verify(serial, model, inventory, adb_inventory, shell, timeout=15,
                    require_cmdline=require_cmdline)
    result['repair'] = {'before': before, 'actions': detail, 'after': result.get('snapshot')}
    if detail.get('error') or not detail.get('root_readonly_restored'):
        result.update(status='failed', message=detail.get('error') or '无法确认根分区恢复只读。')
    elif result['status'] == 'ok':
        result['status'] = 'repaired'
    return result
