"""Package lifecycle driven against isolated device roots."""
from contextlib import contextmanager
import ctypes
import importlib.util
import json
import os
import re
from pathlib import Path
import uuid

from file_transaction import File, Transaction, current, durable_write, pin, sync_dir
from packages import BASE, DEVTOOLS_SETTING, LAYOUTS, PROFILE, STATE, VERSION, json_bytes, load_archive, ALL_LAYOUTS, layout_for, requires_for

ALLOWED = {STATE, *(name for paths in ALL_LAYOUTS.values() for name in paths)}
FIXTURE_FILES = ('dji_camera3', 'qmmf-server', 'dji_gui_on_disp0', 'dji_gui_on_disp1')
FIXTURE_RECORD = '.a5-fixture.json'
RUNTIME_MARKERS = ('foundation-gui.env','foundation-scene.enabled','foundation-status.json',
                   'ui-scene.notify','devtools-ui.enabled','enabled','metadata-enabled',
                   'preview-enabled','zoom','eligible','photo-lut.active','photo-lut.supported',
                   'photo-lut.format','photo-crop.supported','boot-state.json')


def read_state(root):
    state = current(root / STATE)
    if state is None:
        return {}
    data = json.loads(state.data)
    if state.mode != 0o600 or data['protocol'] != 2 or data['profile'] != PROFILE:
        raise ValueError('invalid installed package state')
    packages = data['packages']
    owners(packages)
    check_dependencies(packages)
    return packages


def owners(packages):
    result = {}
    for package, manifest in packages.items():
        if package not in LAYOUTS or manifest['id'] != package or not VERSION.fullmatch(manifest['version']):
            raise ValueError('invalid installed package')
        records = manifest['files']
        if (len(records) != len(layout_for(package,manifest['version'])) or
                {row['path']: row['mode'] for row in records} != layout_for(package,manifest['version'])):
            raise ValueError(f'invalid {package} file ownership')
        if manifest.get('requires') != requires_for(package,manifest['version']):
            raise ValueError('installed dependency declaration differs')
        for row in records:
            name = row['path']
            if name in result:
                raise ValueError(f'overlapping package file: {name}')
            result[name] = {'sha256': row['sha256'], 'mode': row['mode']}
    return result


def check_dependencies(packages):
    foundation = packages.get('foundation')
    version = tuple(map(int, foundation['version'].split('.'))) if foundation else (0, 0, 0)
    for capability, minimum in (('a5CLI', (0, 4, 0)), ('photo-enhance', (0, 4, 1)), ('devtools-ui', (0, 4, 2))):
        if capability not in packages:continue
        generation=tuple(map(int,packages[capability]['version'].split('.')))
        lower,upper=((0,5,2),(0,6,0)) if generation>=(0,5,2) else ((0,5,1),(0,6,0)) if generation>=(0,5,1) else ((0,5,0),(0,6,0)) if generation>=(0,5,0) else (minimum,(0,5,0))
        if not lower <= version < upper:
            raise ValueError(f'{capability} requires Foundation >={".".join(map(str,lower))},<{".".join(map(str,upper))}')

    photo = packages.get('photo-enhance')
    if 'devtools-ui' in packages and photo and tuple(map(int, photo['version'].split('.'))) < (0, 4, 1):
        raise ValueError('photo-enhance requires 0.4.1 or newer alongside devtools-ui')


def check_external_dependents(root,packages):
    if any(os.path.lexists(root/'run/a5-2x/sdk'/name) for name in ('preview-session.enabled','preview-session.sock')):raise RuntimeError('close the signed preview test session before four-package changes')
    if os.path.lexists(root/BASE/'native-journal/pending'):raise RuntimeError('recover the pending native transaction before four-package changes')
    native=root/BASE/'native-capabilities.json'
    foundation=packages.get('foundation',{}).get('version','0.0.0')
    version=tuple(map(int,foundation.split('.')))
    if os.path.lexists(native):
        value=current(native)
        if value.mode!=0o600:raise ValueError('native ledger mode differs')
        ledger=json.loads(value.data)
        if ledger.get('packages') and not (0,5,0)<=version<(0,6,0):
            raise ValueError('uninstall native capabilities before changing Foundation compatibility')
    sdk=root/BASE/'sdk'
    if sdk.exists():
        for marker in sdk.glob('*/installed.json'):
            if marker.resolve()!=marker:raise ValueError('indirect SDK dependency record')
            doc=json.loads(current(marker).data)
            required=doc.get('requires',{}).get('foundation')
            compatible=((0,4,2)<=version<(0,5,0)) if required=='>=0.4.2,<0.5.0' else ((0,4,2)<=version<(0,6,0)) if required=='>=0.4.2,<0.6.0' else False
            if not compatible:raise ValueError('uninstall or repackage the SDK tool before changing Foundation compatibility')


def pause_native(root):
    endpoint=root/'run/a5-2x/sdk/control.sock'
    if not os.path.lexists(endpoint):return False
    import sys
    runtime=Path(__file__).resolve().parents[1]/'runtime'
    sys.path.insert(0,str(runtime))
    from capability_service import request
    request(root,'shutdown')
    import time
    deadline=time.monotonic()+3
    while os.path.lexists(endpoint) and time.monotonic()<deadline:time.sleep(.02)
    if os.path.lexists(endpoint):raise RuntimeError('native service did not stop before four-package update')
    return True


def native_runtime_snapshot(root):
    if not os.path.lexists(root/'run/a5-2x/sdk/control.sock'):return None
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
    from capability_service import request
    return request(root,'status')


def resume_native(root,was_running,packages,previous=None):
    if not was_running:return
    version=tuple(map(int,packages.get('foundation',{}).get('version','0.0.0').split('.')))
    if not (0,5,0)<=version<(0,6,0):return
    # Offline adapter only. Real target lifecycle integration is separately gated.
    if root==Path('/'):raise RuntimeError('native camera lifecycle integration has not been accepted')
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sdk'))
    from native_device import NativeController
    from capability_service import require_runtime
    running=NativeController(root,crypto=os.environ.get('A5_CRYPTO_LIBRARY')).activate()
    native=current(root/BASE/'native-capabilities.json')
    entries=json.loads(native.data)['packages'] if native else {}
    return require_runtime(running,entries,previous)



class PackageDevice:
    """Filesystem lifecycle. A target adapter supplies the boot and service boundaries."""

    @contextmanager
    def lock(self):
        fd = os.open(self.journals / '.lifecycle.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            if ctypes.CDLL(None, use_errno=True).flock(fd, 2 | 4):
                raise RuntimeError('another package lifecycle operation is active')
            yield
        finally:
            os.close(fd)

    def transaction(self):
        return Transaction(self.root, self.pending, ALLOWED)

    def retain(self, state):
        receipt = self.journals / f'{state["phase"]}-{uuid.uuid4().hex}'
        self.pending.rename(receipt)
        sync_dir(self.journals)
        return str(receipt.relative_to(self.root))

    def engineering(self, enabled=None):
        target = Transaction(self.root, self.pending, {DEVTOOLS_SETTING}).target(DEVTOOLS_SETTING)
        if enabled is None:
            file = current(target)
            return file is not None and file.data == b'1\n'
        if type(enabled) is not bool:
            raise ValueError('invalid devtools-ui state')
        with self.lock():
            if self.pending.exists() or 'devtools-ui' not in read_state(self.root):
                raise RuntimeError('devtools-ui is not ready for configuration')
            file = current(target)
            if file is not None and file.data not in (b'0\n', b'1\n'):
                raise RuntimeError('unrecognized engineering preference')
            durable_write(target, File(b'1\n' if enabled else b'0\n', 0o600))
            return enabled

    def quiesce(self, *, check_idle=True):
        """The fixture has no services. Physical targets must stop consumers."""

    def observe(self, packages):
        return self.boot(packages)

    def recover(self):
        with self.lock():
            tx = self.transaction()
            if not self.pending.exists():
                return {'phase':'no-pending','boot':self.observe(read_state(self.root))}
            if not tx.state_file.exists():
                receipt=self.retain({'phase':'discarded-preparation'})
                return {'phase':'discarded-preparation','receipt':receipt,'boot':self.observe(read_state(self.root))}
            state=tx.load();phase=state['phase'];context=current(tx.journal/'native-service.json')
            expected=False;previous_native=None
            if context:
                doc=json.loads(context.data)
                if context.mode!=0o600 or set(doc)!={'schema','running','health'} or doc['schema']!=2 or type(doc['running']) is not bool:raise ValueError('invalid native lifecycle recovery context')
                expected=doc['running'];previous_native=doc['health']
            if phase=='prepared':
                state=tx.rollback();boot=self.observe(read_state(self.root))
                # No installed bytes changed; a failed stop must not prevent journal cancellation.
                if expected and not os.path.lexists(self.root/'run/a5-2x/sdk/control.sock'):resume_native(self.root,True,read_state(self.root),previous_native)
            else:
                running=pause_native(self.root)
                if phase!='committed':
                    self.quiesce(check_idle=False);state=tx.rollback();boot=self.boot(read_state(self.root))
                else:boot=self.observe(read_state(self.root))
                receipt=self.retain(state)
                resume_native(self.root,expected or running,read_state(self.root),previous_native)
                return {'phase':state['phase'],'boot':boot,'receipt':receipt}
            return {'phase':state['phase'],'boot':boot,'receipt':self.retain(state)}

    def rollback_plan(self, selected):
        if (not selected or len(set(selected)) != len(selected)
                or any(package not in LAYOUTS for package in selected)):
            raise ValueError('select known packages to roll back')
        with self.lock():
            if os.path.lexists(self.pending):
                raise RuntimeError('an interrupted transaction needs recovery')
            before = read_state(self.root)
            after, _, history = self.rollback_targets(selected, before)
            return {'before': {key: row['version'] for key, row in before.items()},
                    'after': {key: row['version'] for key, row in after.items()},
                    'history': history}

    def rollback_targets(self, selected, before):
        remaining = set(selected)
        targets = {}
        writes = {}
        history = {}
        # Reused snapshots are verified against their journal pins. Restore
        # only selected package files, then compose a fresh current-state marker.
        folders = sorted((p for p in self.journals.iterdir()
                          if re.fullmatch(r'committed-[a-f0-9]{32}', p.name)),
                         key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for folder in folders:
            if not remaining:
                break
            tx = Transaction(self.root, folder, ALLOWED)
            saved = tx.load()
            if saved['phase'] != 'committed':
                raise RuntimeError('completed package journal differs')
            marker_rows = [(i, row) for i, row in enumerate(saved['files']) if row['name'] == STATE]
            if len(marker_rows) != 1:
                raise ValueError('package journal lacks a unique state marker')
            index, marker = marker_rows[0]
            sides = {}
            for side in ('before', 'after'):
                value = current(folder / f'{index}.{side}')
                if pin(value) != marker[side]:
                    raise RuntimeError('package state snapshot checksum differs')
                if value is None:
                    sides[side] = {}
                else:
                    data = json.loads(value.data)
                    if data.get('profile') != PROFILE or data.get('protocol') != 2 or value.mode != 0o600:
                        raise ValueError('package history profile differs')
                    sides[side] = data['packages']
                    owners(sides[side])
            old, new = sides['before'], sides['after']
            for package in tuple(remaining):
                if old.get(package) == new.get(package):
                    continue
                if before.get(package) != new.get(package):
                    raise RuntimeError(f'current {package} differs from its latest completed history')
                target = old.get(package)
                targets[package] = target
                record_map = {row['path']: row for row in target['files']} if target else {}
                journal_rows = {row['name']: (i, row) for i, row in enumerate(saved['files'])}
                for name in ALL_LAYOUTS[package]:
                    if name not in journal_rows:
                        if name in record_map:raise ValueError('package rollback payload is incomplete')
                        continue
                    i, row = journal_rows[name]
                    value = current(folder / f'{i}.before')
                    if pin(value) != row['before']:
                        raise RuntimeError(f'rollback snapshot checksum differs: {name}')
                    expected = record_map.get(name)
                    if pin(value) != ({'sha256': expected['sha256'], 'mode': expected['mode']} if expected else None):
                        raise ValueError('rollback file does not match the previous manifest')
                    writes[name] = value
                history[package] = folder.name
                remaining.remove(package)
        if remaining:
            raise ValueError('no completed change to roll back for ' + ', '.join(sorted(remaining)))
        after = dict(before)
        for package, manifest in targets.items():
            if manifest is None:
                after.pop(package, None)
            else:
                after[package] = manifest
        check_external_dependents(self.root,after)
        check_dependencies(after)
        owners(after)
        return after, writes, history

    def change(self, install=(), remove=(), *, after_write=None, check=None, expected_versions=None,
               rollback=(), expected_history=None):
        if sum(bool(x) for x in (install, remove, rollback)) != 1:
            raise ValueError('choose one package operation')
        candidates = {}
        for archive in install:
            manifest, files = load_archive(archive)
            package = manifest['id']
            if package in candidates:
                raise ValueError(f'duplicate package: {package}')
            candidates[package] = (manifest, files)
        with self.lock():
            tx = self.transaction()
            if self.pending.exists() or self.pending.is_symlink():
                raise RuntimeError('an interrupted transaction needs recovery')
            before = read_state(self.root)
            if expected_versions is not None and {key: row['version'] for key, row in before.items()} != expected_versions:
                raise RuntimeError('installed versions changed; refresh the package plan')
            previous_files = owners(before)
            after = dict(before)
            writes = {}
            if rollback:
                after, writes, history = self.rollback_targets(rollback, before)
                if expected_history is not None and history != expected_history:
                    raise RuntimeError('rollback history changed; review the plan again')
            for package in remove:
                if package not in after:
                    raise ValueError(f'package not installed: {package}')
                manifest = after.pop(package)
                writes.update({row['path']: None for row in manifest['files']})
            for package, (manifest, files) in candidates.items():
                if package in before and before[package]['version'] == manifest['version']:
                    if before[package] != manifest:
                        raise ValueError('version already installed with different content')
                after[package] = manifest
                writes.update({row['path']:None for row in before.get(package,{}).get('files',[]) if row['path'] not in files})
                writes.update(files)
            check_external_dependents(self.root,after)
            check_dependencies(after)
            owners(after)
            for name, expected in previous_files.items():
                if pin(current(tx.target(name))) != expected:
                    raise RuntimeError(f'installed file differs: {name}')
            writes[STATE] = (File(json_bytes({'protocol': 2, 'profile': PROFILE, 'packages': after}), 0o600)
                             if after else None)
            expected_state = (File(json_bytes({'protocol': 2, 'profile': PROFILE, 'packages': before}), 0o600)
                              if before else None)
            expected = {name: previous_files.get(name) for name in writes}
            expected[STATE] = pin(expected_state)
            tx.prepare(writes, expected)
            stopped = False;native_running=False
            prior_native=None
            try:
                prior_native=native_runtime_snapshot(self.root)
                durable_write(tx.journal/'native-service.json',File(json_bytes({'schema':2,'running':prior_native is not None,'health':prior_native}),0o600))
                native_running=pause_native(self.root)
                self.quiesce()
                stopped = True
                tx.apply(after_write)
                boot = self.boot(after)
                resume_native(self.root,native_running,after,prior_native)
                if check is not None:
                    check(boot)
                state = tx.commit(True)
            except Exception:
                phase = tx.load()['phase']
                if phase != 'prepared':
                    pause_native(self.root)
                    self.quiesce(check_idle=False)
                state = tx.rollback()
                if stopped or phase != 'prepared':self.boot(before)
                self.retain(state)
                if (stopped or phase!='prepared') and native_running:resume_native(self.root,True,before,prior_native)
                elif phase=='prepared' and native_running:resume_native(self.root,True,before,prior_native)
                raise
            return {'phase': state['phase'], 'packages': {key: row['version'] for key, row in after.items()},
                    'boot': boot, 'receipt': self.retain(state)}


class FixtureDevice(PackageDevice):
    """Adapter for the isolated device schema. It executes no host services."""

    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        if self.root == Path('/') or self.root == Path.home():
            raise ValueError('use an isolated fixture root')
        info = current(self.root / FIXTURE_RECORD)
        if info is None:
            raise ValueError('fixture marker missing')
        self.profile = json.loads(info.data)
        if self.profile['id'] != PROFILE or self.profile['fixture'] != 1:
            raise ValueError('fixture profile mismatch')
        self.journals = self.root / '.transactions'
        if self.journals.resolve() != self.journals:
            raise ValueError('indirect journal path')
        self.journals.mkdir(mode=0o700, exist_ok=True)
        self.pending = self.journals / 'pending'

    def boot(self, packages):
        boot_path = self.root / BASE / 'foundation/boot.py'
        if not packages:
            environment = self.root / 'run/a5-2x/foundation-gui.env'
            if environment.parent.resolve() != environment.parent:
                raise ValueError('indirect fixture runtime directory')
            for name in RUNTIME_MARKERS:
                environment.with_name(name).unlink(missing_ok=True)
            response = {'foundation': False, 'a5CLI': False, 'native_services': 'fixture-ready'}
        else:
            script = current(self.transaction().target(f'{BASE}/foundation/boot.py'))
            if pin(script) != owners(packages).get(f'{BASE}/foundation/boot.py') or script is None:
                raise ValueError('installed Foundation boot script differs')
            spec = importlib.util.spec_from_file_location('installed_boot', boot_path)
            module = importlib.util.module_from_spec(spec)
            # Compile installed source without creating unowned caches in the payload.
            exec(compile(script.data, str(boot_path), 'exec'), module.__dict__)
            active = module.prepare(self.root, self.profile)
            if active != packages:
                raise RuntimeError('active package state changed during boot')
            response = {'foundation': True, 'a5CLI': 'a5CLI' in active,
                        'native_services': 'fixture-ready'}
        return response


def create_fixture(root):
    import hashlib
    root = Path(root).absolute()
    root.mkdir(mode=0o700)
    profile = {'fixture': 1, 'id': PROFILE, 'abi': {}}
    folder = root / 'usr/bin'
    folder.mkdir(parents=True)
    for name in FIXTURE_FILES:
        marker = f'fixture stock binary marker for {name}\n'.encode()
        (folder / name).write_bytes(marker)
        profile['abi'][f'/usr/bin/{name}'] = hashlib.sha256(marker).hexdigest()
    durable_write(root / FIXTURE_RECORD, File(json_bytes(profile), 0o600))
    return FixtureDevice(root)
