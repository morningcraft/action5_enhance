"""JSON bridge between the host tools, the CLI and any future Workbench API.

Every subcommand prints exactly one JSON object on stdout and never opens a
browser, a camera UI or the retired host-tools tree:

    status    device phase, recorded progress, materials, sessions, dependencies
    identify  record the camera seen in normal USB mode
    unlock    run the single 9008 session (backup + devinfo + ABL + userdata)
    install   record an external installer's JSON receipt (Root ADB checked first)
    restore   return the boot state to stock from a local session backup
    reset     forget recorded progress (does not touch the camera)

Device state is never re-interpreted by a UI: the same ordering, identity and
restore-digest rules apply to the CLI and to any future front end that calls
this bridge.

Optional host dependencies (PyUSB, edlclient, adb) are probed and reported, and
``A5_EDL_PYTHON`` can point at an interpreter that already has them.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import edl
import images
import prepare
import restore
import usb_devices as usb

STATE_DIR_ENV = 'A5_PREP_STATE_DIR'
IMAGES_DIR_ENV = 'A5_IMAGES_DIR'
PLAYBOOK_SCHEMA = 1


class BridgeError(RuntimeError):
    """A user-facing bridge precondition was not met."""


def state_root(override=None):
    return Path(override) if override else prepare.default_state_root()


def sessions_root(root):
    return Path(root) / 'sessions'


def images_dir(override=None):
    value = str(override) if override else os.environ.get(IMAGES_DIR_ENV)
    return Path(value) if value else None


def latest_session(root):
    """Newest ``prepare-*`` session directory under the session root."""
    root = Path(root)
    if not root.is_dir():
        return None
    candidates = sorted(path for path in root.iterdir()
                        if path.is_dir() and path.name.startswith('prepare-'))
    return candidates[-1] if candidates else None


def unique_session(root, prefix):
    """A session directory name that does not exist yet."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    candidate = root / ('%s-%s' % (prefix, stamp))
    index = 1
    while candidate.exists():
        candidate = root / ('%s-%s-%d' % (prefix, stamp, index))
        index += 1
    return candidate


def _manifest(manifest_path=None):
    return images.load_manifest(path=manifest_path)


def adb_output(timeout=15):
    try:
        result = subprocess.run(['adb', 'devices', '-l'], capture_output=True,
                                text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout if result.returncode == 0 else ''


def adb_shell(target, command, timeout=20):
    result = subprocess.run(['adb', '-t', target['transport'], 'shell', command],
                            capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise BridgeError('adb shell failed: ' + (result.stderr or '')[-200:])
    return result.stdout.strip()


def verify_root(adb_inventory, model):
    """Require the engineering Root ADB camera and prove ``uid=0``."""
    target = usb.require_root_adb(adb_inventory, model)
    if not target:
        raise BridgeError('no engineering Root ADB camera detected; boot the prepared camera '
                          'and connect the data cable first')
    identity = adb_shell(target, 'id')
    if 'uid=0(root)' not in identity:
        raise BridgeError('engineering ADB is not root: ' + identity[:120])
    return {'id': identity, 'transport': target['transport'], 'usb': target['usb'],
            'serial': target['serial']}


def dependencies():
    """Report optional host dependencies without importing heavy modules."""
    status = usb.dependency_status()
    status['edlclient'] = importlib.util.find_spec('edlclient') is not None
    status['adb'] = shutil.which('adb') is not None
    return status


def _inventory(profile):
    try:
        return usb.discover_with_location(ids=usb.ordinary_ids(profile))
    except usb.UsbDependencyError as error:
        return {'mode': 'unavailable', 'ordinary': [], 'edl': [], 'error': str(error)}


def command_status(state_dir=None, images_dir_override=None, profile_path=None,
                   manifest_path=None):
    """Report everything a front end needs, degrading instead of raising."""
    payload = {'ok': True, 'schema': PLAYBOOK_SCHEMA, 'profile': None,
               'dependencies': dependencies(), 'inventory': None, 'adb': None,
               'state': None, 'materials': None, 'sessions': None, 'restore': None}
    profile = None
    try:
        profile = usb.load_profile(profile_path)
        payload['profile'] = {'id': profile.get('id'), 'model': profile.get('model'),
                              'kernel': profile.get('kernel')}
    except usb.UsbError as error:
        payload['profile'] = {'error': str(error)}
    root = state_root(state_dir)
    path = prepare.state_path(root)
    inventory = _inventory(profile) if profile else {'mode': 'unavailable'}
    payload['inventory'] = inventory
    adb_inventory = adb_output()
    try:
        payload['adb'] = (usb.require_root_adb(adb_inventory, profile['model'])
                          if profile else None)
    except usb.UsbError:
        payload['adb'] = None
    try:
        payload['state'] = prepare.status(path, inventory, adb_inventory,
                                          profile['model'] if profile else None)
    except prepare.PrepError as error:
        payload['state'] = {'error': str(error)}
    try:
        payload['materials'] = images.status(images_dir(images_dir_override),
                                             manifest=_manifest(manifest_path),
                                             profile=profile)
    except images.MaterialError as error:
        payload['materials'] = {'ready': False, 'error': str(error)}
    latest = latest_session(sessions_root(root))
    payload['sessions'] = {'root': str(sessions_root(root)),
                           'latest_prepare': str(latest) if latest else None}
    payload['restore'] = {'session': str(latest) if latest else None,
                          'available': bool(latest and (latest / 'receipt.json').is_file())}
    return payload


def command_identify(state_dir=None, images_dir_override=None, profile_path=None,
                     manifest_path=None):
    profile = usb.load_profile(profile_path)
    inventory = usb.discover_with_location(ids=usb.ordinary_ids(profile))
    if inventory['mode'] == 'multiple':
        raise BridgeError('multiple matching USB devices are attached; keep only the camera')
    if inventory['mode'] != 'ordinary':
        raise BridgeError('camera is not in normal USB mode; connect the plain data cable first')
    records = [record for record in inventory['ordinary'] if record.get('serial')]
    if len(records) != 1:
        raise BridgeError('could not identify exactly one camera serial over USB')
    serial = records[0]['serial']
    path = prepare.state_path(state_root(state_dir))
    record = {'mode': 'ordinary', 'serial': serial}
    if records[0].get('location'):
        record['location'] = records[0]['location']
    prepare.record(path, prepare.load(path), 'identify', 'ok', record, serial=serial)
    return {'ok': True, 'serial': serial,
            'state': prepare.status(path, inventory, adb_output(), profile['model'])}


def command_unlock(state_dir=None, images_dir_override=None, profile_path=None,
                   manifest_path=None, serial=None, no_reset=False):
    profile = usb.load_profile(profile_path)
    path = prepare.state_path(state_root(state_dir))
    state = prepare.load(path)
    if (state['steps'].get('identify') or {}).get('status') != 'ok':
        raise BridgeError('identify the camera in normal USB mode before preparing it')
    materials = images.verify(images_dir(images_dir_override),
                              manifest=_manifest(manifest_path), profile=profile)
    inventory = usb.discover_with_location(ids=usb.ordinary_ids(profile))
    record = usb.require_edl(serial or state.get('serial'), inventory)
    target = usb.target_from_record(record)
    if state.get('serial') and state['serial'] != target.serial:
        raise BridgeError('the 9008 camera is not the camera recorded by identify')
    root = sessions_root(state_root(state_dir))
    output = unique_session(root, 'prepare')
    try:
        receipt = edl.run_unlock(materials, output, target, profile=profile,
                                 reset=not no_reset)
    except Exception as error:  # noqa: BLE001 - recorded before the JSON error is returned
        prepare.record(path, prepare.load(path), 'prepare', 'failed',
                       {'session': str(output), 'error': '%s: %s'
                        % (type(error).__name__, error)}, serial=target.serial)
        raise
    prepare.record(path, prepare.load(path), 'prepare', 'ok',
                   {'session': str(output),
                    'materials': {name: item['sha256']
                                  for name, item in materials.receipt()['items'].items()}},
                   serial=target.serial)
    return {'ok': True, 'session': str(output), 'receipt': receipt,
            'state': prepare.status(path, inventory, adb_output(), profile['model'])}


def command_install(state_dir=None, images_dir_override=None, profile_path=None,
                    manifest_path=None, receipt_path=None, receipt_json=None):
    """Record an external installer result; this bridge never installs anything."""
    profile = usb.load_profile(profile_path)
    path = prepare.state_path(state_root(state_dir))
    state = prepare.load(path)
    if (state['steps'].get('prepare') or {}).get('status') != 'ok':
        raise BridgeError('prepare the camera before recording an install result')
    if receipt_json is not None:
        try:
            payload = json.loads(receipt_json)
        except ValueError as error:
            raise BridgeError('install receipt is not valid JSON') from error
    elif receipt_path is not None:
        if str(receipt_path) == '-':
            raw = sys.stdin.read()
        else:
            target = Path(receipt_path)
            if not target.is_file():
                raise BridgeError('install receipt not found: ' + str(target))
            raw = target.read_text()
        try:
            payload = json.loads(raw)
        except ValueError as error:
            raise BridgeError('install receipt is not valid JSON') from error
    else:
        raise BridgeError('install needs an external installer receipt (--receipt PATH or "-")')
    if not isinstance(payload, dict):
        raise BridgeError('install receipt must be a JSON object')
    root = verify_root(adb_output(), profile['model'])
    prepare.record(path, prepare.load(path), 'verify_root', 'ok', root,
                   serial=state.get('serial'))
    result = prepare.run_install(path, prepare.load(path), lambda: payload)
    return {'ok': True, 'install': result, 'verify_root': root,
            'state': prepare.status(path, _inventory(profile), adb_output(), profile['model'])}


def command_restore(state_dir=None, images_dir_override=None, profile_path=None,
                    manifest_path=None, session=None, abl_a=None, abl_a_sha256=None,
                    yes=False, include_userdata=True, no_reset=False, loader=None):
    profile = usb.load_profile(profile_path)
    root = state_root(state_dir)
    session_path = Path(session) if session else latest_session(sessions_root(root))
    if session_path is None:
        raise BridgeError('no preparation session backup is available to restore from')
    plan = restore.load_plan(session_path, abl_a=abl_a, abl_a_sha256=abl_a_sha256)
    if not yes:
        return {'ok': True, 'plan': plan,
                'note': 'pass --yes to write; nothing has been changed'}
    loader_path = images.resolve_loader(directory=images_dir(images_dir_override),
                                        path=loader, manifest=_manifest(manifest_path),
                                        profile=profile)
    inventory = usb.discover_with_location(ids=usb.ordinary_ids(profile))
    record = usb.require_edl(plan.get('serial'), inventory)
    target = usb.target_from_record(record)
    if plan.get('serial') and target.serial != plan['serial']:
        raise BridgeError('the 9008 camera does not match the recorded session serial')
    output = unique_session(sessions_root(root), 'restore')
    receipt = restore.run_restore(plan, output, target, loader_path,
                                  reset=not no_reset, include_userdata=include_userdata)
    state = prepare.reset(prepare.state_path(root))
    return {'ok': True, 'session': str(output), 'receipt': receipt,
            'state': prepare.status(prepare.state_path(root))}


def command_reset(state_dir=None, images_dir_override=None, profile_path=None,
                  manifest_path=None):
    path = prepare.state_path(state_root(state_dir))
    prepare.reset(path)
    return {'ok': True, 'state': prepare.status(path)}


def ensure_runtime():
    """Re-exec into A5_EDL_PYTHON when PyUSB is missing from this interpreter."""
    if os.environ.get('A5_PREP_REEXEC') == '1':
        return
    if usb.dependency_status()['pyusb']:
        return
    override = os.environ.get('A5_EDL_PYTHON')
    if not override:
        return
    target = Path(override)
    if not target.is_file():
        return
    try:
        if Path(sys.prefix).resolve() == target.parent.parent.resolve():
            return
    except OSError:
        return
    environment = dict(os.environ, A5_PREP_REEXEC='1')
    os.execve(str(target), [str(target), str(Path(__file__).resolve()), *sys.argv[1:]],
              environment)


def _common(parser):
    parser.add_argument('--state-dir', type=Path,
                        help='state/session root (default: %s or platform app data)'
                             % STATE_DIR_ENV)
    parser.add_argument('--images-dir', type=Path,
                        help='directory with the four user-supplied materials (%s)'
                             % IMAGES_DIR_ENV)
    parser.add_argument('--profile', type=Path, help='firmware profile JSON override')
    parser.add_argument('--manifest', type=Path, help='materials manifest JSON override')


def _dispatch(args):
    common = dict(state_dir=args.state_dir, images_dir_override=args.images_dir,
                  profile_path=args.profile, manifest_path=args.manifest)
    if args.action == 'status':
        return command_status(**common)
    if args.action == 'identify':
        return command_identify(**common)
    if args.action == 'unlock':
        return command_unlock(**common, serial=args.serial, no_reset=args.no_reset)
    if args.action == 'install':
        return command_install(**common, receipt_path=args.receipt)
    if args.action == 'restore':
        return command_restore(**common, session=args.session, abl_a=args.abl_a,
                               abl_a_sha256=args.abl_a_sha256, yes=args.yes,
                               include_userdata=not args.skip_userdata,
                               no_reset=args.no_reset, loader=args.loader)
    return command_reset(**common)


def main(argv=None):
    ensure_runtime()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest='action', required=True)

    _common(subparsers.add_parser('status', help='device phase, progress, materials, sessions'))
    _common(subparsers.add_parser('identify', help='record the camera in normal USB mode'))

    unlock = subparsers.add_parser('unlock', help='run the single 9008 preparation session')
    _common(unlock)
    unlock.add_argument('--serial', help='expected 9008 serial (default: the identified camera)')
    unlock.add_argument('--no-reset', action='store_true', help='leave the loader running (debug)')

    install = subparsers.add_parser('install', help='record an external installer JSON receipt')
    _common(install)
    install.add_argument('--receipt', required=True,
                         help='installer receipt JSON path, or "-" for stdin')

    restore_cmd = subparsers.add_parser('restore', help='return the boot state to stock')
    _common(restore_cmd)
    restore_cmd.add_argument('--session', type=Path,
                             help='preparation session directory (default: newest)')
    restore_cmd.add_argument('--abl-a', type=Path,
                             help='original slot-A ABL image (needed when the session backup is engineering)')
    restore_cmd.add_argument('--abl-a-sha256', help='SHA-256 of the original slot-A ABL image')
    restore_cmd.add_argument('--loader', type=Path,
                             help='Firehose loader override (default: from --images-dir)')
    restore_cmd.add_argument('--skip-userdata', action='store_true',
                             help='do not write the userdata backup back')
    restore_cmd.add_argument('--no-reset', action='store_true', help='leave the loader running (debug)')
    restore_cmd.add_argument('--yes', action='store_true', help='actually write (default: print the plan)')

    _common(subparsers.add_parser('reset', help='forget recorded progress (not the camera)'))
    args = parser.parse_args(argv)
    try:
        payload = _dispatch(args)
        code = 0 if payload.get('ok', True) else 1
    except (BridgeError, usb.UsbError, images.MaterialError, edl.EdlError,
            restore.RestoreError, prepare.PrepError, OSError, ValueError) as error:
        payload = {'ok': False, 'error': '%s: %s' % (type(error).__name__, error)}
        code = 1
    except Exception as error:  # noqa: BLE001 - the CLI must always emit one JSON object
        payload = {'ok': False, 'error': '%s: %s' % (type(error).__name__, error)}
        code = 1
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == '__main__':
    sys.exit(main())
