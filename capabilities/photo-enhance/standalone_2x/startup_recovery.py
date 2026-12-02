"""One bounded, receipt-authorised camera recovery attempt per QMMF generation.

This module deliberately owns neither a watcher nor QMMF.  It only decides
whether the already-running guard may start *dji_camera3* once.  Missing PID,
exit status 1 and a stale GUI trace are intentionally insufficient evidence.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import time

COOLDOWN_NS = 60 * 1_000_000_000
# The target's cold-start camera log can be MBs before the camera fault.  Eight
# MiB remains bounded while avoiding a false "old crash" decision solely due to
# normal startup verbosity.
MAX_LOG_BYTES = 8 * 1024 * 1024


def _atomic_json(path, value):
    part = path.with_name(path.name + '.part')
    part.write_text(json.dumps(value, sort_keys=True))
    part.replace(path)


def _boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def _start_ticks(pid):
    text = Path('/proc', str(pid), 'stat').read_text()
    return text[text.rfind(')') + 2:].split()[19]


def current_qmmf(execute=subprocess.run, *, start_ticks=_start_ticks):
    result = execute(['pidof', 'qmmf-server'], capture_output=True, text=True, timeout=.5)
    pids = result.stdout.split() if result.returncode == 0 else []
    if len(pids) != 1:
        return None
    try:
        return {'pid': pids[0], 'start_ticks': start_ticks(pids[0])}
    except OSError:
        return None


def current_camera(execute=subprocess.run, *, start_ticks=_start_ticks, proc_root=Path('/proc')):
    result = execute(['pidof', 'dji_camera3'], capture_output=True, text=True, timeout=.5)
    pids = result.stdout.split() if result.returncode == 0 else []
    if len(pids) != 1:
        return None
    try:
        pid = pids[0]
        if (Path(proc_root) / pid / 'exe').resolve().name != 'dji_camera3':
            return None
        return {'pid': pid, 'start_ticks': start_ticks(pid)}
    except OSError:
        return None


def _default_probe(base, execute):
    try:
        result = execute([str(Path(base) / 'qmmf_recorder_ready')], capture_output=True,
                         text=True, timeout=1)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _default_power(base):
    try:
        from startup_power_state import read_power_state
        return read_power_state(base)
    except BaseException as error:
        return {'known': False, 'normal_on': None, 'reason': str(error)}


def _shutdown_active(execute):
    try:
        result = execute(['systemctl', 'is-active', 'poweroff.target', 'shutdown.target',
                          'reboot.target'], capture_output=True, text=True, timeout=1)
        # `systemctl is-active A B C` commonly returns 3 when all three are
        # inactive.  Treat that exact, complete three-line answer as safe;
        # bus errors, empty/truncated output and unknown/deactivating states
        # are deliberately unsafe rather than silently becoming False.
        states = result.stdout.strip().splitlines()
        return not (len(states) == 3 and all(state.strip() == 'inactive' for state in states))
    except (OSError, subprocess.TimeoutExpired):
        return True


def _camera_unit_startable(execute):
    """Only an explicitly stopped unit may be started by recovery.

    An ExecStart shell can be active/activating before it has exec'd the camera
    PID.  Treating that gap as absent would make `systemctl start` a no-op and
    consume the sole recovery budget against someone else's OEM lifecycle.
    """
    try:
        result = execute(['systemctl', 'show', 'dji_camera3', '-p', 'ActiveState', '-p', 'MainPID'],
                         capture_output=True, text=True, timeout=1)
        fields = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
        return fields.get('ActiveState') in ('inactive', 'failed') and fields.get('MainPID') == '0'
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def _load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        return None


def _new_signal11(receipt):
    """Accept only appended bytes from the receipt's exact file identity.

    A rotated/truncated/oversized log is unknown, not evidence.  The launch
    shell execs dji_camera3, so the receipt launch PID is the native PID.
    """
    cursor = receipt.get('log_cursor')
    launch_pid = str(receipt.get('launch_pid', ''))
    if not isinstance(cursor, dict) or not launch_pid:
        return False
    try:
        target = Path(cursor['path']); stat = target.stat()
        offset = int(cursor['offset'])
        if stat.st_dev != int(cursor['dev']) or stat.st_ino != int(cursor['ino']):
            return False
        size = stat.st_size - offset
        if offset < 0 or size <= 0 or size > MAX_LOG_BYTES:
            return False
        with target.open('rb') as handle:
            handle.seek(offset); data = handle.read(size).decode('utf-8', 'replace')
    except (OSError, KeyError, TypeError, ValueError):
        return False
    # Target cam.log shape: ``11-06 14:49:11.262 1915 2282 ...
    # cam_signal_handler ... cam_svc receive signal:11``.  Keep PID and the
    # handler/signal on the *same* appended record; independent ``any`` tests
    # could otherwise combine two unrelated processes into false authority.
    return re.search(
        r'(?mi)^\S+\s+\S+\s+' + re.escape(launch_pid) +
        r'\s+\d+\b[^\n]*\bcam_signal_handler\b[^\n]*'
        r'\bcam_svc\s+receive\s+signal\s*:\s*11\b', data) is not None


def _receipt_authorizes(receipt, boot, qmmf):
    if not isinstance(receipt, dict) or receipt.get('schema') != 1:
        return False
    if receipt.get('boot_id') != boot or receipt.get('role') != 'camera':
        return False
    return receipt.get('qmmf') == qmmf


def _new_ready_receipt(run, boot, qmmf, old_receipt, camera):
    receipt = _load(Path(run) / 'camera-launch.json')
    if not _receipt_authorizes(receipt, boot, qmmf) or receipt.get('status') != 'ready':
        return None
    if receipt.get('launch_pid') != camera['pid'] or receipt.get('launch_start_ticks') != camera['start_ticks']:
        return None
    if (receipt.get('launch_pid'), receipt.get('launch_start_ticks')) == (
            old_receipt.get('launch_pid'), old_receipt.get('launch_start_ticks')):
        return None
    return receipt


def _consume_budget(run, boot, qmmf, now_ns):
    path = Path(run) / 'startup-recovery-budget.json'
    old = _load(path) or {}
    generation = {'boot_id': boot, 'qmmf': qmmf}
    old_generation = old.get('generation', {})
    if old_generation == generation:
        return False
    # QMMF can respawn in the same boot.  A new generation does not bypass the
    # global 60s cooldown, while a new boot starts a new monotonic epoch.
    if (isinstance(old_generation, dict) and old_generation.get('boot_id') == boot and
            now_ns - int(old.get('consumed_ns', 0)) < COOLDOWN_NS):
        return False
    # A different generation is a fresh, explicitly identified boot/QMMF pair.
    _atomic_json(path, {'schema': 1, 'generation': generation, 'consumed_ns': now_ns,
                        'cooldown_ns': COOLDOWN_NS})
    return True


def attempt_startup_recovery(run, base, notify, *, execute=subprocess.run,
                             read_power=None, probe=None, clock_ns=time.monotonic_ns,
                             signal_reader=None, camera_reader=None,
                             sleep=time.sleep, wait_seconds=5):
    """Return a concise outcome; mutation is exactly reset-failed/start camera."""
    run = Path(run); base = Path(base)
    def defer(reason):
        # A late QMMF registration is expected during a slow boot.  The guard
        # may re-check it, but repeated identical passive defers must not turn
        # into an unbounded persistent log stream.
        path = run / 'startup-recovery-defer.json'; old = _load(path) or {}
        now = clock_ns()
        if old.get('reason') != reason or now - int(old.get('mono_ns', 0)) >= COOLDOWN_NS:
            _atomic_json(path, {'schema': 1, 'reason': reason, 'mono_ns': now})
            notify('startup_recovery_deferred', reason=reason, installation='retained')
        return False
    if (run / 'maintenance').exists() or (run / 'pending.job').exists():
        return defer('maintenance_or_pending_job')
    boot = _boot_id()
    receipt = _load(run / 'camera-launch.json')
    qmmf = current_qmmf(execute)
    if qmmf is None or not _receipt_authorizes(receipt, boot, qmmf):
        return defer('missing_or_stale_gate_receipt')
    initial_receipt = receipt
    power = (read_power or _default_power)(base)
    if power.get('known') is not True or power.get('normal_on') is not True:
        return defer('gui_power_not_formally_on')
    if _shutdown_active(execute):
        return defer('shutdown_target_active_or_unknown')
    status = receipt.get('status')
    if status == 'deferred_timeout':
        cause = 'owned_gate_deferred'
    elif status == 'ready' and (signal_reader or _new_signal11)(receipt):
        cause = 'fresh_native_signal11'
    else:
        return defer('no_owned_defer_or_fresh_signal11')
    checker = probe or (lambda: _default_probe(base, execute))
    if not checker() or current_qmmf(execute) != qmmf or not checker() or current_qmmf(execute) != qmmf:
        return defer('qmmf_not_stably_registered')
    # The two Recorder checks take time.  Re-read all ownership permissions
    # immediately before consuming budget/mutating so an OEM close/USB action
    # cannot race into a camera start.
    if (run / 'maintenance').exists() or (run / 'pending.job').exists():
        return defer('maintenance_or_pending_job_after_probe')
    power = (read_power or _default_power)(base)
    if power.get('known') is not True or power.get('normal_on') is not True:
        return defer('gui_power_not_formally_on_after_probe')
    if _shutdown_active(execute) or current_qmmf(execute) != qmmf:
        return defer('shutdown_or_qmmf_changed_after_probe')
    # A new gate invocation may have replaced our receipt while the two probe
    # calls ran.  Re-read and re-authorize cause/identity before budget use.
    receipt = _load(run / 'camera-launch.json')
    if receipt != initial_receipt or not _receipt_authorizes(receipt, boot, qmmf):
        return defer('receipt_changed_before_mutation')
    status = receipt.get('status')
    if status == 'deferred_timeout':
        cause = 'owned_gate_deferred'
    elif status == 'ready' and (signal_reader or _new_signal11)(receipt):
        cause = 'fresh_native_signal11'
    else:
        return defer('cause_changed_before_mutation')
    camera_reader = camera_reader or (lambda: current_camera(execute))
    if camera_reader() is not None:
        return defer('camera_already_running')
    if not _camera_unit_startable(execute):
        return defer('camera_unit_not_explicitly_stopped')
    now_ns = clock_ns()
    if not _consume_budget(run, boot, qmmf, now_ns):
        return defer('budget_exhausted_or_cooling')
    notify('startup_recovery_attempt', cause=cause, qmmf=qmmf, installation='retained')
    # Budget is intentionally consumed before either command: a timeout must
    # never cause a duplicate start on the next polling pass.
    try:
        if ((run / 'maintenance').exists() or (run / 'pending.job').exists() or
                _shutdown_active(execute) or current_qmmf(execute) != qmmf or
                (read_power or _default_power)(base).get('normal_on') is not True or
                camera_reader() is not None or not _camera_unit_startable(execute)):
            notify('startup_recovery_command_failed', cause=cause, error='ownership_changed_before_start', installation='retained')
            return False
        execute(['systemctl', 'reset-failed', 'dji_camera3'], capture_output=True, text=True, timeout=2)
        result = execute(['systemctl', 'start', 'dji_camera3'], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired) as error:
        notify('startup_recovery_command_failed', cause=cause, error=str(error), installation='retained')
        return False
    if result.returncode != 0:
        notify('startup_recovery_command_failed', cause=cause, returncode=result.returncode, installation='retained')
        return False
    # systemd start rc=0 can mean a no-op or only that the job was queued.
    # Wait for a distinct native process and its own ready gate receipt.
    deadline = clock_ns() + int(wait_seconds * 1_000_000_000)
    while clock_ns() < deadline:
        camera = camera_reader()
        if camera and current_qmmf(execute) == qmmf:
            fresh = _new_ready_receipt(run, boot, qmmf, receipt, camera)
            if fresh:
                _atomic_json(run / 'startup-recovery-result.json', {
                    'schema': 1, 'state': 'ready', 'cause': cause, 'camera': camera,
                    'qmmf': qmmf, 'receipt_launch_pid': fresh['launch_pid']})
                notify('startup_recovery_started', cause=cause, qmmf=qmmf, camera=camera, installation='retained')
                return True
        sleep(.1)
    _atomic_json(run / 'startup-recovery-result.json', {
        'schema': 1, 'state': 'deferred_new_camera_not_ready', 'cause': cause, 'qmmf': qmmf})
    notify('startup_recovery_command_failed', cause=cause, error='new_camera_or_gate_ready_receipt_not_observed', installation='retained')
    return False
