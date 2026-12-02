"""JSON bridge between the host tools, the CLI and any future Workbench API.

Every subcommand prints exactly one JSON object on stdout and never opens a
browser, a camera UI or the retired host-tools tree:

    status    device phase, recorded progress, materials, sessions, dependencies
    identify  record the camera seen in normal USB mode
    unlock    run a single 9008 session, preserving userdata by default
    verify-boot  wait for the same camera and verify Root ADB/services
    repair    recover fixed orphan Foundation service redirects with Root ADB
    install   record an external installer's JSON receipt (Root ADB checked first)
    restore   preview/confirm session rollback or explicitly supplied stock backups
    reset     forget recorded progress (does not touch the camera)

Device state is never re-interpreted by a UI: the same ordering, identity and
restore-digest rules apply to the CLI and to any future front end that calls
this bridge.

Optional host dependencies (PyUSB, edlclient, adb) are probed and reported, and
``A5_EDL_PYTHON`` can point at an interpreter that already has them.
"""
import argparse
from contextlib import contextmanager, redirect_stdout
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

import abl_derive
import edl
import boot
import images
import prepare
import restore
import usb_devices as usb
import routes
import usb_state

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
                                text=True, timeout=timeout, env=dict(os.environ, ADB_LIBUSB='0'))
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout if result.returncode == 0 else ''


def adb_shell(target, command, timeout=20, input_text=None):
    """Keep Python source on stdin and only a fixed interpreter on argv."""
    if input_text is not None:
        if command != boot.PYTHON_STDIN:
            raise BridgeError('stdin execution requires the fixed target Python command')
        # On this target/tool combination, ``-T -x`` entered the remote
        # Python REPL and the boot snapshot hung until timeout.  ``-T`` alone
        # was verified to provide the required non-PTY stdin pipe and exits
        # after EOF; do not add ``-x`` to this fixed invocation.
        arguments = ['shell', '-T', '/usr/bin/python3', '-B', '-']
    else:
        arguments = ['shell', command]
    result = subprocess.run(['adb', '-t', target['transport'], *arguments],
                            input=input_text, capture_output=True, text=True,
                            timeout=timeout, env=dict(os.environ, ADB_LIBUSB='0'))
    if result.returncode != 0:
        raise BridgeError('adb shell failed: ' + (result.stderr or '')[-200:])
    return result.stdout.strip()


def verify_root(adb_inventory, model, expected_usb=None):
    """Require the engineering Root ADB camera and prove ``uid=0``."""
    target = usb.require_root_adb(adb_inventory, model, expected_usb=expected_usb)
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
        return usb_state.inventory(profile=profile)
    except (usb.UsbDependencyError, OSError, RuntimeError, ValueError) as error:
        return {'mode': 'unavailable', 'ordinary': [], 'edl': [], 'qdl': [], 'error': str(error)}


def selected_route(state):
    return routes.route_info(state.get('route', routes.LEGACY_ROUTE))


def route_locked(state):
    return bool((state.get('boot_session') and state.get('boot_verification', {}).get('status')
                 in ('pending', 'needs_replug', 'failed'))
                or state.get('steps', {}).get('prepare', {}).get('status')
                in ('ok', 'failed', 'in-progress'))


def material_options(state, profile, manifest_path=None):
    route = selected_route(state)['id']
    if route == routes.SELF_BUILT_ROUTE and manifest_path is not None:
        raise BridgeError('self-built route uses its pinned built-in manifest')
    return {'route': route, 'profile': profile,
            'manifest': _manifest(manifest_path) if route == routes.LEGACY_ROUTE else None}


def session_route(session):
    path = Path(session) / 'receipt.json'
    receipt = json.loads(path.read_text())
    return routes.route_info(receipt.get('route', routes.LEGACY_ROUTE))


def preparation_result(session):
    if not session:
        return None
    path = Path(session) / 'receipt.json'
    if not path.is_file():
        return None
    receipt = json.loads(path.read_text())
    fields = ('route', 'devinfo_generated', 'devinfo_sha256', 'abl_sha256',
              'devinfo', 'userdata_skipped', 'rollback_errors', 'rollback_error')
    return {name: receipt.get(name) for name in fields}


def _material_hash(materials, partition):
    items = (materials or {}).get('items') if isinstance(materials, dict) else None
    if not isinstance(items, dict):
        return None
    matches = [item.get('sha256') for item in items.values()
               if isinstance(item, dict) and item.get('partition') == partition]
    return matches[0] if len(matches) == 1 else None


def _verified_entry(writes, name, expected):
    item = writes.get(name)
    return (isinstance(item, dict) and item.get('verified') is True
            and _sha256(expected) and item.get('sha256') == expected)


def _twice_backup(receipt, name, expected):
    item = (receipt.get('backup') or {}).get(name + '.bin')
    return (isinstance(item, dict) and item.get('twice') is True
            and _sha256(expected) and item.get('sha256') == expected)


def _sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(char in '0123456789abcdef' for char in value)


def _derived_abl_proof(receipt):
    """Validate the self-built session's derived-ABL metadata.

    The legacy route proves the engineering ABL from a pinned user material.
    The self-built route has no ABL material: the candidate must instead prove
    it was derived in this very session from the twice-read stock ``abl_a`` and
    that the patched payload still matches the reviewed contract.
    """
    derived = receipt.get('abl_derived')
    abl_hashes = receipt.get('abl_hashes')
    if not isinstance(derived, dict) or not isinstance(abl_hashes, dict):
        return None
    source = derived.get('source_sha256')
    source_slot = derived.get('source_slot')
    if source_slot not in ('abl_a', 'abl_b'):
        return None
    if not _sha256(source) or source != abl_derive.STOCK_ABL_SHA256:
        return None
    # The current live slot is the source on the normal path; on the recovery
    # path the source is this Workbench's own serial-bound stock backup.
    if abl_hashes.get(source_slot) != source and not (
            derived.get('source_kind') == 'session-backup'
            and isinstance(derived.get('source_session'), str)):
        return None
    if derived.get('payload_sha256') != abl_derive.DERIVED_PAYLOAD_SHA256:
        return None
    if not _sha256(derived.get('derived_sha256')):
        return None
    patches = derived.get('patches')
    if not isinstance(patches, list) or len(patches) != 2:
        return None
    for index, item in enumerate(patches):
        if (not isinstance(item, dict) or item.get('index') != index
                or not isinstance(item.get('offset'), int) or item.get('offset') < 0
                or not isinstance(item.get('size'), int) or item.get('size') != 4):
            return None
        new_hex = item.get('new_hex')
        if not isinstance(new_hex, str) or len(new_hex) != 8:
            return None
        try:
            bytes.fromhex(new_hex)
        except ValueError:
            return None
    return derived


def _verified_unlock_receipt(receipt, serial, expected_abl, expected_devinfo, expected_userdata=None):
    """Prove writes/no-ops from the actual EDL receipt, never booleans alone."""
    target = receipt.get('target') if isinstance(receipt, dict) else None
    if (not isinstance(receipt, dict) or receipt.get('ok') is not True
            or receipt.get('serial') != serial or not isinstance(target, dict)
            or target.get('serial') != serial or 'error' in receipt
            or 'rollback_errors' in receipt or 'rollback_error' in receipt):
        return False
    writes = receipt.get('writes')
    if not isinstance(writes, dict):
        return False
    if expected_abl is None:
        # Self-built route: the ABL was derived after the backup and has no
        # user material; require the derivation record instead.
        derived = _derived_abl_proof(receipt)
        if receipt.get('route') != routes.SELF_BUILT_ROUTE or derived is None:
            return False
        if receipt.get('abl_sha256') != derived.get('derived_sha256'):
            return False
        effective_abl = derived['derived_sha256']
    else:
        if not _sha256(expected_abl):
            return False
        # The receipt's pinned material identity must agree with the exact
        # verified input selected before opening this session.
        if receipt.get('abl_sha256') != expected_abl or _material_hash(receipt.get('materials'), 'abl') != expected_abl:
            return False
        effective_abl = expected_abl
    for name in ('abl_a', 'abl_b'):
        if _verified_entry(writes, name, effective_abl):
            continue
        # A no-op slot is acceptable only when the twice-read original hash is
        # recorded as already equal to the pinned engineering ABL.
        if receipt.get('abl_hashes', {}).get(name) == effective_abl and _twice_backup(receipt, name, effective_abl):
            continue
        return False
    # Legacy routes must remain bound to the operator-selected material.  D1
    # has no devinfo material, so it instead proves its generated receipt hash.
    if expected_devinfo is not None and receipt.get('devinfo_sha256') not in (None, expected_devinfo):
        return False
    devinfo_expected = expected_devinfo or receipt.get('devinfo_sha256')
    if not _sha256(devinfo_expected):
        return False
    devinfo_ok = _verified_entry(writes, 'devinfo', devinfo_expected)
    # Minimal D1 can be already unlocked; its before/after digest and the
    # independently twice-read backup must all agree.
    if not devinfo_ok:
        devinfo_ok = (receipt.get('devinfo_status') == 'already-unlocked'
                      and receipt.get('devinfo_before_sha256') == devinfo_expected
                      and receipt.get('devinfo_after_sha256') == devinfo_expected
                      and _twice_backup(receipt, 'devinfo', devinfo_expected))
    if not devinfo_ok:
        return False
    if expected_userdata is not None:
        return (_sha256(expected_userdata)
                and _material_hash(receipt.get('materials'), 'userdata') == expected_userdata
                and _verified_entry(writes, 'userdata', expected_userdata))
    return True


def _verified_restore_receipt(receipt, serial, entries):
    target = receipt.get('target') if isinstance(receipt, dict) else None
    if (not isinstance(receipt, dict) or receipt.get('ok') is not True
            or receipt.get('serial') != serial or not isinstance(target, dict)
            or target.get('serial') != serial or 'error' in receipt
            or 'rollback_errors' in receipt or 'rollback_error' in receipt
            or not isinstance(receipt.get('writes'), dict)):
        return False
    for name, item in entries.items():
        expected = item.get('sha256')
        if not _verified_entry(receipt['writes'], name, expected):
            return False
        source = (receipt.get('sources') or {}).get(name, {})
        if not isinstance(source, dict) or source.get('sha256') != expected:
            return False
    return True


def _post_write_warning(path, session, serial, warning, operation=None):
    """Best-effort state preservation after a verified write completed."""
    state = prepare.load(path)
    state['boot_session'] = str(session)
    state['boot_verification'] = {'status': 'pending', 'serial': serial,
                                  'message': '写入已校验，启动尚待确认。请换普通数据线并唤醒相机。',
                                  'warning': warning}
    state['postprocess_warning'] = warning
    if operation:
        state['postprocess_operation'] = operation
    prepare.save(path, state)


@contextmanager
def _dispatch_stdout_to_stderr():
    """Keep dependency chatter out of the bridge's one-object stdout contract."""
    stdout, stderr = sys.stdout, sys.stderr
    try:
        stdout.flush()
        stdout_fd, stderr_fd = stdout.fileno(), stderr.fileno()
    except (AttributeError, OSError):
        with redirect_stdout(stderr):
            yield
        return
    saved_fd = os.dup(stdout_fd)
    try:
        os.dup2(stderr_fd, stdout_fd)
        with redirect_stdout(stderr):
            yield
    finally:
        try:
            sys.stdout.flush()
        finally:
            os.dup2(saved_fd, stdout_fd)
            os.close(saved_fd)



@contextmanager
def mutation(root):
    """Serialize host preparation writes across separate bridge processes."""
    import fcntl
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'operation.lock').open('a') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise BridgeError('another preparation operation is in progress') from error
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def serialized(function):
    from functools import wraps
    @wraps(function)
    def call(*args, **kwargs):
        root = state_root(kwargs.get('state_dir', args[0] if args else None))
        with mutation(root):
            return function(*args, **kwargs)
    return call


def observed_guard(profile, state, inventory, adb_inventory):
    """Read extension ownership only on the exact already-selected camera."""
    guard = state.get('data_guard') or boot.data_guard()
    if state.get('serial') and inventory.get('mode') == 'ordinary':
        try:
            target = boot.select_target(state['serial'], inventory, adb_inventory, profile['model'])
            if target:
                return boot.data_guard(boot.inspect(target, adb_shell))
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            # Unknown means preserve /data and require explicit destructive consent.
            return boot.data_guard()
    return guard


def boot_result(state):
    return state.get('boot_verification') or {'status': 'pending'}


def save_boot(path, result, session=None):
    state = prepare.load(path)
    state['boot_verification'] = result
    if session:
        state['boot_session'] = str(session)
    if result.get('snapshot'):
        state['data_guard'] = boot.data_guard(result['snapshot'])
    prepare.save(path, state)
    target = Path(state.get('boot_session', '')) / 'receipt.json'
    if state.get('boot_session') and target.is_file():
        receipt = json.loads(target.read_text())
        receipt['boot_verification'] = result
        receipt['complete'] = result['status'] in ('ok', 'repaired')
        if result.get('repair'):
            receipt['repair'] = result['repair']
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
        temporary.replace(target)
    return state


def require_userdata_confirmation(include_userdata, confirmation, serial):
    if not isinstance(include_userdata, bool):
        raise BridgeError('include_userdata must be a boolean')
    if include_userdata and confirmation != serial:
        raise BridgeError('userdata replacement requires a second camera-serial confirmation')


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
    state = prepare.load(path)
    route = selected_route(state)
    payload['route'] = route
    payload['route_change_allowed'] = not route_locked(state)
    payload['routes'] = routes.list_routes()
    inventory = _inventory(profile) if profile else {'mode': 'unavailable'}
    payload['inventory'] = inventory
    adb_inventory = adb_output()
    try:
        expected_usb = ((inventory.get('ordinary') or [{}])[0].get('location')
                        if inventory.get('mode') == 'ordinary' else None)
        payload['adb'] = (usb.require_root_adb(adb_inventory, profile['model'],
                                               expected_usb=expected_usb)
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
                                             **material_options(state, profile, manifest_path))
    except images.MaterialError as error:
        payload['materials'] = {'ready': False, 'error': str(error)}
    state = prepare.load(path)
    guard = observed_guard(profile, state, inventory, adb_inventory) if profile else boot.data_guard()
    payload['data_guard'] = guard
    payload['extensions_installed'] = guard['extensions_installed']
    payload['boot_verification'] = boot_result(state)
    payload['boot_session'] = state.get('boot_session')
    payload['restore_pending'] = state.get('restore_pending')
    payload['usb_state'] = usb_state.status(profile=profile, serial=state.get('serial'),
                                           inventory=inventory, adb_text=adb_inventory)
    latest = latest_session(sessions_root(root))
    payload['sessions'] = {'root': str(sessions_root(root)),
                           'latest_prepare': str(latest) if latest else None}
    payload['preparation_result'] = preparation_result(latest)
    payload['restore'] = {'session': str(latest) if latest else None,
                          'available': bool(latest and (latest / 'receipt.json').is_file())}
    return payload


def command_usb_state(state_dir=None, images_dir_override=None, profile_path=None,
                      manifest_path=None):
    profile = usb.load_profile(profile_path)
    state = prepare.load(prepare.state_path(state_root(state_dir)))
    return {'ok': True, 'usb_state': usb_state.status(profile=profile, serial=state.get('serial'))}


@serialized
def command_route(state_dir=None, images_dir_override=None, profile_path=None,
                  manifest_path=None, route=None):
    info = routes.route_info(route)
    path = prepare.state_path(state_root(state_dir))
    state = prepare.load(path)
    if route_locked(state):
        raise BridgeError('a preparation session exists; finish verification or explicitly reset progress before changing route')
    state['route'] = info['id']
    prepare.save(path, state)
    return {'ok': True, 'route': info, 'routes': routes.list_routes(),
            'state': prepare.status(path)}


@serialized
def command_identify(state_dir=None, images_dir_override=None, profile_path=None,
                     manifest_path=None):
    profile = usb.load_profile(profile_path)
    inventory = _inventory(profile)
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
    state = prepare.load(path)
    state['data_guard'] = observed_guard(profile, state, inventory, adb_output())
    prepare.save(path, state)
    return {'ok': True, 'serial': serial,
            'state': prepare.status(path, inventory, adb_output(), profile['model'])}


def command_unlock(state_dir=None, images_dir_override=None, profile_path=None,
                   manifest_path=None, serial=None, no_reset=False,
                   include_userdata=False, confirm_userdata=None, expected_route=None):
    root = state_root(state_dir)
    with mutation(root):
        profile = usb.load_profile(profile_path)
        path = prepare.state_path(root)
        state = prepare.load(path)
        existing = state['steps'].get('prepare') or {}
        if existing.get('status') in ('ok', 'in-progress'):
            raise BridgeError('preparation was already submitted; check boot or restore the session before retrying')
        if existing.get('status') == 'failed' and existing.get('receipt', {}).get('session'):
            raise BridgeError('a failed preparation session is recorded; review it before another write')
        route = selected_route(state)
        if expected_route is not None and expected_route != route['id']:
            raise BridgeError('selected route changed; refresh the preparation page before writing')
        if route['id'] == routes.SELF_BUILT_ROUTE and include_userdata:
            raise BridgeError('self-built route preserves userdata and does not permit include-userdata')

        # A 9008 device already exposes its serial.  The normal-USB identify step
        # is therefore an optional binding, not a prerequisite for a direct EDL
        # session.  Require the caller to pass the exact EDL serial (the UI shows
        # it as a confirmation) and bind the state to that single target before
        # any material verification or write.
        inventory = _inventory(profile)
        record = usb.require_edl(serial or state.get('serial'), inventory)
        target = usb.target_from_record(record)
        recorded_serial = state.get('serial')
        if recorded_serial and recorded_serial != target.serial:
            raise BridgeError('the 9008 camera is not the camera recorded by identify')
        if not recorded_serial:
            prepare.record(path, state, 'identify', 'ok',
                           {'mode': 'edl', 'serial': target.serial}, serial=target.serial)
            state = prepare.load(path)
        require_userdata_confirmation(include_userdata, confirm_userdata, target.serial)
        materials = images.verify(images_dir(images_dir_override),
                                  include_userdata=include_userdata,
                                  **material_options(state, profile, manifest_path))
        material_receipt = materials.receipt()
        expected_abl = _material_hash(material_receipt, 'abl')
        expected_devinfo = _material_hash(material_receipt, 'devinfo')
        expected_userdata = _material_hash(material_receipt, 'userdata') if include_userdata else None
        output = unique_session(sessions_root(root), 'prepare')
        guard = state.get('data_guard') or boot.data_guard()
        prepare.record(path, state, 'prepare', 'in-progress', {'session': str(output)},
                       serial=target.serial)
        try:
            receipt = edl.run_unlock(materials, output, target, profile=profile,
                                     reset=not no_reset, include_userdata=include_userdata,
                                     extensions_installed=guard['extensions_installed'],
                                     data_guard=guard)
            if not receipt.get('ok'):
                raise BridgeError('EDL writes did not verify; inspect the saved session')
        except Exception as error:
            prepare.record(path, prepare.load(path), 'prepare', 'failed',
                           {'session': str(output), 'error': '%s: %s' % (type(error).__name__, error)},
                           serial=target.serial)
            save_boot(path, {'status': 'failed', 'message': str(error)}, output)
            raise
        verification = {'status': 'pending', 'serial': target.serial,
                        'message': '写入已校验，启动尚待确认。请换普通数据线并唤醒相机。'}
        try:
            prepare.record(path, prepare.load(path), 'prepare', 'ok',
                           {'session': str(output),
                            'materials': {name: item['sha256']
                                          for name, item in materials.receipt()['items'].items()}},
                           serial=target.serial)
            save_boot(path, verification, output)
            current = prepare.status(path, inventory, '', profile['model'])
        except Exception as error:
            # The EDL session has already returned.  Only a receipt with each
            # required readback can make a bookkeeping failure non-fatal.
            if not _verified_unlock_receipt(receipt, target.serial, expected_abl,
                                            expected_devinfo, expected_userdata):
                raise
            warning = 'writes verified, follow-up status failed: %s: %s' % (
                type(error).__name__, error)
            try:
                _post_write_warning(path, output, target.serial, warning, operation='unlock')
            except Exception:
                # The in-progress record predates the write and deliberately
                # remains a retry barrier even if persistence is unavailable.
                pass
            return {'ok': True, 'complete': False, 'warning': warning,
                    'session': str(output), 'receipt': receipt,
                    'userdata_skipped': not include_userdata,
                    'extensions_installed': guard['extensions_installed'],
                    'boot_verification': dict(verification, warning=warning),
                    'route': route, 'devinfo_generated': receipt.get('devinfo_generated'),
                    'devinfo_sha256': receipt.get('devinfo_sha256'),
                    'abl_sha256': receipt.get('abl_sha256'), 'cmdline': None,
                    'state': None}
        return {'ok': True, 'complete': False, 'session': str(output), 'receipt': receipt,
                'userdata_skipped': not include_userdata,
                'extensions_installed': guard['extensions_installed'],
                'boot_verification': verification, 'route': route,
                'devinfo_generated': receipt.get('devinfo_generated'),
                'devinfo_sha256': receipt.get('devinfo_sha256'),
                'abl_sha256': receipt.get('abl_sha256'), 'cmdline': None,
                'state': current}


def command_verify_boot(state_dir=None, images_dir_override=None, profile_path=None,
                        manifest_path=None, timeout=120):
    root = state_root(state_dir)
    with mutation(root):
        profile = usb.load_profile(profile_path)
        path = prepare.state_path(root)
        state = prepare.load(path)
        if not state.get('serial') or not state.get('boot_session'):
            raise BridgeError('no preparation or restore session is awaiting boot verification')
        restore_pending = state.get('restore_pending')
        stock_restore = bool(restore_pending) or bool(state.get('boot_session') and
            'restore-' in Path(str(state.get('boot_session'))).name)
        result = boot.verify(state['serial'], profile['model'], lambda: _inventory(profile),
                             lambda: adb_output(timeout=3), adb_shell, timeout=timeout,
                             require_cmdline=selected_route(state)['requires_cmdline'],
                             stock=stock_restore)
        save_boot(path, result)
        if result['status'] in ('ok', 'repaired'):
            updated = prepare.load(path)
            if updated.get('restore_pending') == state.get('boot_session'):
                updated.pop('restore_pending', None)
                updated.pop('postprocess_operation', None)
                prepare.save(path, updated)
        if result['status'] == 'ok' and (state['steps'].get('prepare') or {}).get('status') == 'ok':
            prepare.record(path, prepare.load(path), 'verify_root', 'ok',
                           result, serial=state['serial'])
        return {'ok': True, 'complete': result['status'] in ('ok', 'repaired'),
                'boot_verification': result, 'session': state['boot_session'],
                'route': selected_route(state), 'cmdline': result.get('cmdline'),
                'root': result.get('root'), 'services': result.get('services'),
                'state': prepare.status(path)}


def command_repair(state_dir=None, images_dir_override=None, profile_path=None,
                   manifest_path=None, confirm_serial=None):
    root = state_root(state_dir)
    with mutation(root):
        profile = usb.load_profile(profile_path)
        path = prepare.state_path(root)
        state = prepare.load(path)
        if not state.get('serial') or confirm_serial != state['serial'] or not state.get('boot_session'):
            raise BridgeError('startup repair requires confirmation of the selected session camera')
        result = boot.repair(state['serial'], profile['model'], lambda: _inventory(profile),
                             lambda: adb_output(timeout=3), adb_shell,
                             require_cmdline=selected_route(state)['requires_cmdline'])
        save_boot(path, result)
        if result['status'] == 'repaired' and (state['steps'].get('prepare') or {}).get('status') == 'ok':
            prepare.record(path, prepare.load(path), 'verify_root', 'ok', result,
                           serial=state['serial'])
        return {'ok': True, 'complete': result['status'] == 'repaired',
                'boot_verification': result, 'session': state['boot_session'],
                'route': selected_route(state), 'cmdline': result.get('cmdline'),
                'root': result.get('root'), 'services': result.get('services'),
                'state': prepare.status(path)}


@serialized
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
    if state.get('boot_verification', {}).get('status') in ('pending', 'needs_replug', 'failed'):
        raise BridgeError('verify camera startup before installing extensions')
    boot_target = (state.get('boot_verification') or {}).get('target') or {}
    root = verify_root(adb_output(), profile['model'],
                       expected_usb=boot_target.get('usb'))
    prepare.record(path, prepare.load(path), 'verify_root', 'ok', root,
                   serial=state.get('serial'))
    result = prepare.run_install(path, prepare.load(path), lambda: payload)
    return {'ok': True, 'install': result, 'verify_root': root,
            'state': prepare.status(path, _inventory(profile), adb_output(), profile['model'])}


def command_restore(state_dir=None, images_dir_override=None, profile_path=None,
                    manifest_path=None, session=None, abl_a=None, abl_a_sha256=None,
                    yes=False, include_userdata=False, no_reset=False, loader=None,
                    mode='session', original_manifest=None, plan_sha256=None,
                    confirm_userdata=None):
    root = state_root(state_dir)
    with mutation(root):
        profile = usb.load_profile(profile_path)
        existing_state = prepare.load(prepare.state_path(root))
        session_path = Path(session) if session else latest_session(sessions_root(root))
        if session_path is None:
            raise BridgeError('no preparation session backup is available to restore from')
        plan = restore.load_plan(session_path, abl_a=abl_a, abl_a_sha256=abl_a_sha256,
                                 mode=mode, include_userdata=include_userdata,
                                 original_manifest=original_manifest)
        if not yes:
            return {'ok': True, 'plan': plan,
                    'note': 'nothing has been changed; confirm this exact plan to write'}
        if existing_state.get('restore_pending'):
            raise BridgeError('a restore is awaiting boot verification; do not repeat the write')
        if not plan_sha256 or plan_sha256 != plan['plan_sha256']:
            raise BridgeError('restore plan changed or was not confirmed; preview a fresh plan')
        require_userdata_confirmation(include_userdata, confirm_userdata, plan['serial'])
        source_route = session_route(session_path)
        loader_path = images.resolve_loader(directory=images_dir(images_dir_override), path=loader,
                                            **material_options({'route': source_route['id']}, profile, manifest_path))
        inventory = _inventory(profile)
        record = usb.require_edl(plan.get('serial'), inventory)
        target = usb.target_from_record(record)
        if not plan.get('serial') or target.serial != plan['serial']:
            raise BridgeError('the 9008 camera does not match the recorded session serial')
        output = unique_session(sessions_root(root), 'restore')
        path = prepare.state_path(root)
        state = prepare.load(path)
        if state.get('serial') and state['serial'] != target.serial:
            raise BridgeError('restore differs from the camera selected in this workbench')
        state['serial'] = target.serial
        state['route'] = source_route['id']
        state['boot_session'] = str(output)
        state['boot_verification'] = {'status': 'pending', 'serial': target.serial}
        state['restore_pending'] = str(output)
        prepare.save(path, state)
        try:
            receipt = restore.run_restore(plan, output, target, loader_path,
                                          reset=not no_reset, include_userdata=include_userdata)
            if not receipt.get('ok'):
                raise BridgeError('restore writes did not verify')
        except Exception as error:
            save_boot(path, {'status': 'failed', 'message': str(error)}, output)
            raise
        verification = {'status': 'pending', 'serial': target.serial,
                        'message': '恢复写入已校验，启动尚待确认。'}
        try:
            state = prepare.load(path)
            # A restore invalidates all prepare/Root/install achievements from before it.
            state['steps'] = {}
            prepare.save(path, state)
            save_boot(path, verification, output)
            current = prepare.status(path)
        except Exception as error:
            if not _verified_restore_receipt(receipt, target.serial, plan['entries']):
                raise
            warning = 'writes verified, follow-up status failed: %s: %s' % (
                type(error).__name__, error)
            try:
                _post_write_warning(path, output, target.serial, warning, operation='restore')
            except Exception:
                pass
            return {'ok': True, 'complete': False, 'warning': warning,
                    'session': str(output), 'receipt': receipt,
                    'boot_verification': dict(verification, warning=warning), 'state': None}
        return {'ok': True, 'complete': False, 'session': str(output), 'receipt': receipt,
                'boot_verification': verification, 'state': current}


def command_reset(state_dir=None, images_dir_override=None, profile_path=None,
                  manifest_path=None):
    root = state_root(state_dir)
    with mutation(root):
        path = prepare.state_path(root)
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
                        help='directory containing verified user-supplied engineering materials (%s)'
                             % IMAGES_DIR_ENV)
    parser.add_argument('--profile', type=Path, help='firmware profile JSON override')
    parser.add_argument('--manifest', type=Path, help='materials manifest JSON override')


def _dispatch(args):
    common = dict(state_dir=args.state_dir, images_dir_override=args.images_dir,
                  profile_path=args.profile, manifest_path=args.manifest)
    if args.action == 'status':
        return command_status(**common)
    if args.action == 'route':
        return command_route(**common, route=args.route)
    if args.action == 'usb-state':
        return command_usb_state(**common)
    if args.action == 'identify':
        return command_identify(**common)
    if args.action == 'unlock':
        return command_unlock(**common, serial=args.serial, no_reset=args.no_reset,
                              include_userdata=args.include_userdata, confirm_userdata=args.confirm_userdata,
                              expected_route=args.expected_route)
    if args.action == 'verify-boot':
        return command_verify_boot(**common, timeout=args.timeout)
    if args.action == 'repair':
        return command_repair(**common, confirm_serial=args.confirm_serial)
    if args.action == 'install':
        return command_install(**common, receipt_path=args.receipt)
    if args.action == 'restore':
        return command_restore(**common, session=args.session, abl_a=args.abl_a,
                               abl_a_sha256=args.abl_a_sha256, yes=args.yes,
                               include_userdata=args.include_userdata,
                               no_reset=args.no_reset, loader=args.loader, mode=args.mode,
                               original_manifest=args.original_manifest, plan_sha256=args.plan_sha256,
                               confirm_userdata=args.confirm_userdata)
    return command_reset(**common)


def _userdata_options(parser):
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument('--skip-userdata', dest='include_userdata', action='store_false')
    choices.add_argument('--include-userdata', dest='include_userdata', action='store_true')
    parser.set_defaults(include_userdata=False)
    parser.add_argument('--confirm-userdata', help='second explicit serial confirmation for userdata replacement')


def main(argv=None):
    ensure_runtime()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest='action', required=True)

    _common(subparsers.add_parser('status', help='device phase, progress, materials, sessions'))
    _common(subparsers.add_parser('identify', help='record the camera in normal USB mode'))
    _common(subparsers.add_parser('usb-state', help='read-only host USB and authorization classification'))
    select_route = subparsers.add_parser('route', help='select a registered local preparation route')
    _common(select_route)
    select_route.add_argument('--route', required=True)

    unlock = subparsers.add_parser('unlock', help='run the single 9008 preparation session')
    _common(unlock)
    _userdata_options(unlock)
    unlock.add_argument('--expected-route', help='require the route displayed by the caller')
    unlock.add_argument('--serial', help='expected 9008 serial (default: the identified camera)')
    unlock.add_argument('--no-reset', action='store_true', help='leave the loader running (debug)')

    verify_boot = subparsers.add_parser('verify-boot', help='verify boot without repeating EDL writes')
    _common(verify_boot)
    verify_boot.add_argument('--timeout', type=float, default=120)
    repair_boot = subparsers.add_parser('repair', help='repair orphan Foundation service redirects')
    _common(repair_boot)
    repair_boot.add_argument('--confirm-serial', required=True)

    install = subparsers.add_parser('install', help='record an external installer JSON receipt')
    _common(install)
    install.add_argument('--receipt', required=True,
                         help='installer receipt JSON path, or "-" for stdin')

    restore_cmd = subparsers.add_parser('restore', help='preview and confirm session rollback or original backups')
    _common(restore_cmd)
    restore_cmd.add_argument('--session', type=Path,
                             help='preparation session directory (default: newest)')
    restore_cmd.add_argument('--abl-a', type=Path,
                             help='original slot-A ABL image (needed when the session backup is engineering)')
    restore_cmd.add_argument('--abl-a-sha256', help='SHA-256 of the original slot-A ABL image')
    restore_cmd.add_argument('--loader', type=Path,
                             help='Firehose loader override (default: from --images-dir)')
    _userdata_options(restore_cmd)
    restore_cmd.add_argument('--mode', choices=('session','stock'), default='session')
    restore_cmd.add_argument('--original-manifest', type=Path)
    restore_cmd.add_argument('--plan-sha256')
    restore_cmd.add_argument('--no-reset', action='store_true', help='leave the loader running (debug)')
    restore_cmd.add_argument('--yes', action='store_true', help='actually write (default: print the plan)')

    _common(subparsers.add_parser('reset', help='forget recorded progress (not the camera)'))
    args = parser.parse_args(argv)
    try:
        with _dispatch_stdout_to_stderr():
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
