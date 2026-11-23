"""Validate the active packages before enabling the shared GUI diagnostics."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

BASE = Path('data/local/a5-2x')
RUN = Path('run/a5-2x')
STATE = BASE / 'active-packages.json'
LIB = BASE / 'foundation/liba5_gui_scene.so'
ENV = RUN / 'foundation-scene.enabled'
DEVTOOLS = RUN / 'devtools-ui.enabled'
NOTIFY = RUN / 'ui-scene.notify'
BOOT_STATUS = RUN / 'foundation-status.json'
KNOWN_PACKAGES = frozenset(('foundation', 'a5CLI', 'photo-enhance', 'devtools-ui'))
FOUNDATION_05_RUNTIME = frozenset((
    BASE / 'foundation/capability_manifest.py',
    BASE / 'foundation/capability_crypto.py',
    BASE / 'foundation/capability_worker.py',
    BASE / 'foundation/capability_slots.py',
    BASE / 'foundation/capability_broker.py',
    BASE / 'foundation/capability_service.py',
    BASE / 'foundation/liba5_capability_policy.so',
    BASE / 'foundation/liba5_foundation_slots.so',
    Path('usr/lib/systemd/system/a5-native-slots.service'),
))


def digest(path):
    with path.open('rb') as source:
        checksum = hashlib.sha256()
        for block in iter(lambda: source.read(128 * 1024), b''):
            checksum.update(block)
        return checksum.hexdigest()


def regular(root, name):
    path = root / name
    if path.resolve(strict=True) != path:
        raise ValueError(f'indirect path: {name}')
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
        raise ValueError(f'unsafe file: {name}')
    return path, stat.S_IMODE(info.st_mode)


def verify_files(root, packages):
    seen = set()
    for package in packages.values():
        for row in package['files']:
            name = Path(row['path'])
            if (name.is_absolute() or '..' in name.parts or name in seen
                    or not (name.is_relative_to(BASE) or name.is_relative_to('usr/lib/systemd/system'))):
                raise ValueError('invalid package file ownership')
            seen.add(name)
            path, mode = regular(root, name)
            if mode != row['mode'] or digest(path) != row['sha256']:
                raise ValueError(f'package file differs: {name}')
    return seen


def atomic(path, data):
    fd, name = tempfile.mkstemp(prefix='.a5-boot-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'wb') as target:
            target.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def verify(root, profile):
    state_path, mode = regular(root, STATE)
    state = json.loads(state_path.read_bytes())
    if mode != 0o600 or state['profile'] != profile['id'] or state['protocol'] != 2:
        raise ValueError('package state does not match the profile')
    packages = state['packages']
    if (not isinstance(packages, dict) or 'foundation' not in packages
            or set(packages).difference(KNOWN_PACKAGES)
            or any(not isinstance(value, dict) or key != value.get('id')
                   or value.get('protocol') != 2 or value.get('profile') != profile['id']
                   for key, value in packages.items())):
        raise ValueError('invalid active package state')
    for name, sha in profile['abi'].items():
        path, _ = regular(root, name.lstrip('/'))
        if digest(path) != sha:
            raise ValueError(f'unsupported firmware component: {name}')
    for name, leaf in profile.get('aliases', {}).items():
        link = root / name.lstrip('/')
        if not link.is_symlink() or link.resolve(strict=True) != link.parent / leaf:
            raise ValueError(f'unsupported vendor alias: {name}')
    paths = verify_files(root, packages)
    if LIB not in paths:
        raise ValueError('Foundation GUI library is not registered')
    foundation = packages['foundation']
    try:
        foundation_version = tuple(map(int, foundation['version'].split('.')))
    except (AttributeError, ValueError):
        raise ValueError('invalid Foundation version') from None
    if foundation_version >= (0, 5, 0):
        missing = FOUNDATION_05_RUNTIME.difference(paths)
        if missing:
            raise ValueError('Foundation native runtime is not registered: ' + str(sorted(map(str, missing))[0]))
    if foundation_version >= (0,5,1):
        required={BASE/'foundation'/name for name in ('capability_gui.py','capability_command.py','native-adapters.json')}
        if not required<=paths:raise ValueError('Foundation adapter runtime is not registered')
        policy=json.loads((root/BASE/'foundation/native-adapters.json').read_bytes())
        if policy!={'schema':1,'profile':profile['id'],'enabled':False,'policy':'offline-only'}:
            raise ValueError('adapter target activation requires a separately accepted policy')
    if foundation_version >= (0,5,2):
        required={BASE/'foundation'/name for name in ('capability_renderer.py','preview_session.py','release-policy-public.pem')}
        if not required<=paths:raise ValueError('Foundation preview-session runtime is not registered')
    return packages


def prepare(root, profile):
    run = root / RUN
    run.mkdir(parents=True, exist_ok=True)
    if (run.resolve() != run or run.stat().st_uid != os.geteuid() or
            run.stat().st_mode & 0o022):
        raise ValueError('unsafe runtime directory')
    (root / ENV).unlink(missing_ok=True)
    (root / DEVTOOLS).unlink(missing_ok=True)
    (root / BOOT_STATUS).unlink(missing_ok=True)
    for name in ('enabled', 'metadata-enabled', 'preview-enabled', 'boot-state.json',
                 'zoom','eligible','photo-aspect','photo-lut.active','photo-lut.supported',
                 'photo-lut.format','photo-crop.supported','lut-resource-status.json',
                 'camera-status.json','liveview-status.json'):
        (run / name).unlink(missing_ok=True)
    packages = verify(root, profile)
    # Clear any old activation hint; this candidate never enables target adapters.
    for hint in ('adapters.enabled','preview-session.enabled'):
        gate=root/RUN/'sdk'/hint
        if os.path.lexists(gate):
            regular(root,RUN/'sdk'/hint);gate.unlink()
    if 'a5CLI' in packages or 'photo-enhance' in packages:
        # Preserve the mapped inode on repeated starts in the same boot.
        note = root / NOTIFY
        if not note.exists() and not note.is_symlink():
            atomic(note, bytes(16))
        path, mode = regular(root, NOTIFY)
        if mode != 0o600 or path.stat().st_size != 16:
            raise ValueError('unsafe scene notification')
    else:
        (root / NOTIFY).unlink(missing_ok=True)
    if 'photo-enhance' in packages:
        from runpy import run_path
        script = root / BASE / 'photo_boot.py'
        run_path(str(script))['prepare'](root / BASE, run, root)
    atomic(root / ENV, b'1\n')
    if 'devtools-ui' in packages:
        atomic(root / DEVTOOLS, b'1\n')
    status = {'protocol': 2, 'ready': True, 'packages': {
        key: row['version'] for key, row in packages.items()}}
    atomic(root / BOOT_STATUS, json.dumps(status, sort_keys=True).encode())
    return packages


def main():
    try:
        root = Path('/')
        profile = json.loads(Path(__file__).with_name('profile.json').read_bytes())
        prepare(root, profile)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SystemExit(f'Foundation inactive: {error}')


if __name__ == '__main__':
    main()
