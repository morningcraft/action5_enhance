"""Preparation state machine for the Action 5 Pro host tools.

The authoritative progress lives in a small JSON file on the host instead of a
browser page: the wizard must survive USB unplugs, a closed browser and a
sleeping operator.  This module owns only the ordering rules:

    identify -> prepare -> verify_root -> install

* ``identify`` records the camera serial seen in normal USB mode.
* ``prepare`` is the single 9008 session (backup + unlock + engineering images).
* ``verify_root`` accepts the engineering Root ADB target.
* ``install`` records the result of an external installer.  There is no hidden
  dependency on any retired host-tool tree: the caller passes a callback that
  returns the installer's JSON receipt, and this module only orders and stores it.

Nothing here talks to a camera: callers pass in inventory/ADB observations and
receipts, which keeps the ordering testable without hardware.
"""
import json
import os
from pathlib import Path
import sys
import time

STEPS = ('identify', 'prepare', 'verify_root', 'install')
PHASES = ('absent', 'ordinary', 'edl', 'root_adb', 'multiple')
GUARDS = {
    'prepare': ('identify',),
    'verify_root': ('prepare',),
    'install': ('verify_root',),
}
LABELS = {
    'identify': '确认相机身份',
    'prepare': '备份并写入工程引导',
    'verify_root': '核对 Root ADB',
    'install': '安装照片扩展',
}
STATE_SCHEMA = 1
STATE_DIR_ENV = 'A5_PREP_STATE_DIR'
STATE_NAME = 'prepare-state.json'


class PrepError(RuntimeError):
    """A preparation ordering or state rule was violated."""


def default_state_root():
    """Host state directory: explicit env override, then platform app data."""
    override = os.environ.get(STATE_DIR_ENV)
    if override:
        return Path(override)
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Application Support/Action5 Prep'
    if sys.platform == 'win32':
        base = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData/Local')
        return Path(base) / 'Action5 Prep'
    base = os.environ.get('XDG_STATE_HOME') or str(Path.home() / '.local/state')
    return Path(base) / 'action5-prep'


def state_path(root=None):
    """State file inside a state root (or the explicit root itself when it is a file name)."""
    root = Path(root) if root is not None else default_state_root()
    if root.suffix == '.json':
        return root
    return root / STATE_NAME


def new_state():
    return {'schema': STATE_SCHEMA, 'serial': None, 'steps': {}, 'updated': None}


def load(path):
    path = Path(path)
    if not path.is_file():
        return new_state()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise PrepError('state file is not readable JSON: ' + str(path)) from error
    if not isinstance(data, dict) or data.get('schema') != STATE_SCHEMA:
        raise PrepError('state file schema mismatch: ' + str(path))
    data.setdefault('steps', {})
    return data


def save(path, state):
    state['updated'] = int(time.time())
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    temporary.replace(path)
    return state


def reset(path, archive=True):
    """Forget recorded progress, keeping the previous state as a dated archive."""
    path = Path(path)
    previous = load(path)
    if archive and previous['steps']:
        history = path.parent / 'state-history'
        history.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        candidate = history / ('%s-%s.json' % (path.stem, stamp))
        index = 1
        while candidate.exists():
            candidate = history / ('%s-%s-%d.json' % (path.stem, stamp, index))
            index += 1
        candidate.write_text(json.dumps(previous, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    state = new_state()
    save(path, state)
    return state


def _usb_location_matches(usb, expected):
    values = {str(expected), str(expected).lower()}
    try:
        values.add(str(int(str(expected), 16)))
    except ValueError:
        pass
    return usb in values or (usb.endswith('X') and usb[:-1] in values)


def phase(inventory, adb_output, model):
    """Classify the current device situation from independent observations."""
    if not model:
        raise PrepError('an ADB product model is required to classify the device phase')
    if (inventory or {}).get('mode') == 'multiple':
        return 'multiple'
    prepared = [line for line in (adb_output or '').splitlines()[1:]
                if len(line.split()) > 1 and line.split()[1] == 'device'
                and 'product:' + model in line.split()]
    if not prepared and (inventory or {}).get('mode') == 'ordinary':
        rows = (inventory or {}).get('ordinary') or []
        location = rows[0].get('location') if len(rows) == 1 else None
        if location:
            # adb can omit product after an engineering reboot.  The USB
            # location already identifies the selected physical camera.
            for line in (adb_output or '').splitlines()[1:]:
                words = line.split()
                if len(words) < 2 or words[1] != 'device':
                    continue
                usb = next((word.split(':', 1)[1] for word in words
                            if word.startswith('usb:')), None)
                if usb and _usb_location_matches(usb, location):
                    prepared.append(line)
    if prepared:
        return 'root_adb'
    return (inventory or {}).get('mode') or 'absent'


def _completed(state, step):
    return ((state['steps'].get(step) or {}).get('status')) == 'ok'


def next_step(state, current_phase):
    """Return the next step that is allowed to run right now, or ``None``."""
    for step in STEPS:
        if _completed(state, step):
            continue
        missing = [name for name in GUARDS.get(step, ()) if not _completed(state, name)]
        if missing:
            return None
        if step == 'identify' and current_phase != 'ordinary':
            return None
        if step == 'prepare' and current_phase != 'edl':
            return None
        if step in ('verify_root', 'install') and current_phase != 'root_adb':
            return None
        return step
    return None


def record(path, state, step, status, receipt=None, serial=None):
    """Record one step result, enforcing order and camera identity."""
    if step not in STEPS:
        raise PrepError('unknown step: ' + str(step))
    if status not in ('ok', 'failed', 'in-progress'):
        raise PrepError('unknown status: ' + str(status))
    missing = [name for name in GUARDS.get(step, ()) if not _completed(state, name)]
    if missing:
        raise PrepError('step order violated; missing: '
                        + ', '.join(LABELS.get(name, name) for name in missing))
    if serial:
        serial = serial.upper()
        if state['serial'] and state['serial'] != serial:
            raise PrepError('camera serial differs from the recorded one; refusing to continue '
                            'across cameras')
        state['serial'] = serial
    state['steps'][step] = {'status': status, 'at': int(time.time()),
                            'receipt': receipt or {}}
    save(path, state)
    return state


def run_install(path, state, callback):
    """Record an external installer result.

    ``callback`` is a zero-argument callable that returns the installer's JSON
    receipt.  A raised exception or a receipt with an ``error`` value records a
    failed install and is re-raised, so the caller never sees a false success.
    """
    if not _completed(state, 'verify_root'):
        raise PrepError('step order violated; missing: ' + LABELS['verify_root'])
    try:
        receipt = callback()
    except Exception as error:
        record(path, state, 'install', 'failed',
               {'error': '%s: %s' % (type(error).__name__, error)})
        raise
    if not isinstance(receipt, dict):
        receipt = {'result': receipt}
    status = 'failed' if receipt.get('error') else 'ok'
    record(path, state, 'install', status, receipt)
    if status != 'ok':
        raise PrepError('external installer reported an error: ' + str(receipt.get('error')))
    return receipt


def status(path, inventory=None, adb_output='', model=None):
    """Return the recorded progress plus the next allowed action."""
    state = load(path)
    current_phase = phase(inventory, adb_output, model) if inventory is not None else None
    done = [step for step in STEPS if _completed(state, step)]
    return {
        'serial': state['serial'],
        'phase': current_phase,
        'completed': done,
        'next': next_step(state, current_phase) if current_phase else None,
        'steps': {step: {'label': LABELS[step],
                         'status': (state['steps'].get(step) or {}).get('status', 'pending')}
                  for step in STEPS},
    }


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['status', 'record', 'reset'])
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--step')
    parser.add_argument('--result', choices=['ok', 'failed', 'in-progress'])
    parser.add_argument('--receipt', default='{}')
    parser.add_argument('--serial')
    args = parser.parse_args()
    try:
        if args.action == 'reset':
            payload = reset(args.state)
        elif args.action == 'record':
            if not args.step or not args.result:
                parser.error('record needs --step and --result')
            state = record(args.state, load(args.state), args.step, args.result,
                           json.loads(args.receipt), args.serial)
            payload = {step: state['steps'][step]['status'] for step in STEPS}
        else:
            payload = status(args.state)
    except (PrepError, ValueError) as error:
        payload = {'error': str(error)}
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if 'error' not in payload else 1


if __name__ == '__main__':
    sys.exit(main())
