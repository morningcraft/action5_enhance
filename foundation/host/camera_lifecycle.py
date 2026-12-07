"""Local acceptance adapter for an already-rooted, explicitly selected Action 5 Pro."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

from file_transaction import File, current, durable_write, sync_dir
from lifecycle import ALLOWED, PackageDevice, RUNTIME_MARKERS, read_state
from packages import BASE, DEVTOOLS_LIB, PROFILE, STATE, UNITS

CAMERA_UNITS = ('qmmf-server', 'dji_camera3', 'gui', 'sub_gui')
GUI_NAMES = ('dji_gui_on_disp0', 'dji_gui_on_disp1')
SHARED_GUI = f'/{BASE}/foundation/liba5_gui_scene.so'
OLD_ROOTS = (f'/{BASE}', '/data/local/a5-open-lifecycle')
OLD_UNITS = {
    f'/{UNITS}/a5-2x-prepare.service', f'/{UNITS}/a5-2x-watch.service',
    f'/{UNITS}/a5-power-trace.service',
    *(f'/{UNITS}/{name}.service.d/91-a5-2x.conf' for name in CAMERA_UNITS),
}
OLD_LINKS = {f'/{UNITS}/multi-user.target.wants/{name}': f'/{UNITS}/{name}'
             for name in ('a5-2x-watch.service', 'a5-power-trace.service')}
LEGACY_LUT_PINS = {f'/{BASE}/builtin-labels.json', *(
    f'/{BASE}/photo-luts/{name}.a5lt' for name in ('lan', 'mei', 'ju', 'zhu'))}
PHOTO_MAPS = {'qmmf-server': 'liba5_2x_native.so', 'dji_camera3': 'liba5_2x_camera.so',
              **dict.fromkeys(GUI_NAMES, 'liba5_2x_gui.so')}
STAGE_RE = re.compile(r'/data/local/a5-foundation-test\.[a-f0-9]{16}\Z')


def digest(file, algorithm='sha256'):
    checksum = hashlib.new(algorithm)
    with file.open('rb') as source:
        for block in iter(lambda: source.read(128 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def present(path):
    return os.path.lexists(path)


def identify_file(path):
    info = path.lstat()
    if info.st_uid != os.geteuid():
        raise ValueError(f'file owner differs: {path.name}')
    if stat.S_ISLNK(info.st_mode):
        return {'link': os.readlink(path)}
    if stat.S_ISDIR(info.st_mode):
        return {'directory_inode': info.st_ino, 'device': info.st_dev}
    if stat.S_ISREG(info.st_mode):
        return {'sha256': digest(path), 'mode': stat.S_IMODE(info.st_mode)}
    raise ValueError(f'unexpected file type: {path.name}')


def tree_identity(path):
    info = identify_file(path)
    if 'directory_inode' not in info:
        raise RuntimeError(f'expected a parked directory: {path.name}')
    entries = {}
    for item in sorted(path.rglob('*')):
        entry = identify_file(item)
        if 'directory_inode' in entry:
            entry = {'directory_mode': stat.S_IMODE(item.lstat().st_mode)}
        entries[item.relative_to(path).as_posix()] = entry
    serialized = json.dumps(entries, sort_keys=True, separators=(',', ':')).encode()
    return {'tree_sha256': hashlib.sha256(serialized).hexdigest(),
            'mode': stat.S_IMODE(path.lstat().st_mode)}


def matches_identity(path, expected):
    identity = tree_identity(path) if 'tree_sha256' in expected else identify_file(path)
    return identity == expected


def mapped(paths, generation, process):
    pid, _ = generation[process][0]
    entries = {}
    for line in paths(f'/proc/{pid}/maps').read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6:
            entries[fields[-1]] = fields[-2]
    return entries


def rename_verified(source, destination, expected):
    if present(destination):
        raise RuntimeError(f'occupied destination: {destination.name}')
    if not matches_identity(source, expected):
        raise RuntimeError(f'source changed: {source.name}')
    source.rename(destination)
    sync_dir(source.parent)
    if destination.parent != source.parent:
        sync_dir(destination.parent)
    if not matches_identity(destination, expected):
        raise RuntimeError(f'rename verification failed: {destination.name}')


class CameraDevice(PackageDevice):
    def __init__(self, stage, services, *, root=Path('/'), journals=None):
        self.root = root
        self.stage = stage
        self.service = services
        self.journals = stage / 'journal' if journals is None else journals
        self.journals.mkdir(mode=0o700, exist_ok=True)
        self.pending = self.journals / 'pending'
        self.park_record = stage / 'legacy.json'
        self.warm_reload = None

    def at(self, name):
        return self.root / str(name).lstrip('/')

    def profile(self):
        return json.loads((self.stage / 'target-profile.json').read_bytes())

    def verify_profile(self):
        profile = self.profile()
        if profile['id'] != PROFILE:
            raise RuntimeError('unexpected profile')
        if self.root == Path('/'):
            host = os.uname()
            if host.release != profile['kernel'] or host.machine != profile['architecture']:
                raise RuntimeError('unsupported kernel or architecture')
        for name, sha in profile['abi'].items():
            path = self.at(name)
            if path.resolve(strict=True) != path or digest(path) != sha:
                raise RuntimeError(f'unsupported firmware component: {name}')

    def quiesce(self, *, check_idle=True):
        if check_idle:
            prior = self.service.native.preflight_idle()
            self.service.prepare_idle_aod_exit(prior['generation'])
            if self.root == Path('/'):
                from warm_reload import WarmReload
                self.warm_reload = WarmReload(self.stage,self.service)
                self.warm_reload.admit(prior['generation'])
                try:
                    self.warm_reload.start()
                    from warm_reload import context_bytes
                    durable_write(self.pending/'warm-context.json',File(context_bytes(
                        self.service.native.current_boot_id(),self.transaction().load(),self.warm_reload.folder.name),0o600))
                except Exception:
                    self.warm_reload.close()
                    raise
        if not check_idle and self.root == Path('/') and self.warm_reload is None and self.pending.exists():
            from warm_reload import WarmReload,boot_ns,check_recovery_context,context_bytes,SYSTEM,OVERRIDE
            generation=self.service.native.service_generation()
            manager=WarmReload(self.stage,self.service)
            complete=all(len(rows)==1 for rows in generation.values())
            context=None
            if not complete or os.path.lexists(SYSTEM/'gui.service.d'/OVERRIDE):
                context=check_recovery_context(current(self.pending/'warm-context.json'),
                    self.service.native.current_boot_id(),self.transaction().load())
                manager.retire_recovery(context)
            if all(len(rows)==1 for rows in generation.values()):
                if not self.service.native.sdk_idle_status().get('ok'):
                    raise RuntimeError('wait for a normal idle camera before recovery')
                manager.admit(generation)
            else:
                # Only an explicit interrupted-operation recovery may renew its
                # same-boot intent when consumers are partly or fully stopped.
                # Bind to the exact pending file snapshots, never a new boot.
                if context is None:
                    raise RuntimeError('missing interrupted warm context')
                if any(len(rows)>1 for rows in generation.values()):
                    raise RuntimeError('ambiguous native generation during recovery')
                if generation.get('dji_camera3') and not self.service.native.sdk_idle_status().get('ok'):
                    raise RuntimeError('camera is busy during interrupted-operation recovery')
                manager.display_ready(generation)
                manager.prepared_ns=boot_ns()
            self.warm_reload=manager
            try:
                manager.start()
                durable_write(self.pending/'warm-context.json',File(context_bytes(
                    self.service.native.current_boot_id(),self.transaction().load(),manager.folder.name),0o600))
            except Exception:
                manager.close()
                raise
        try:
            for unit in ('a5-photo-watch', 'a5-foundation'):
                if self.service.active(unit):
                    self.service.command('systemctl', 'stop', unit)
            self.service.stop_services()
        except Exception:
            try:
                if check_idle:
                    self.boot(read_state(self.root))
            except Exception:
                pass
            raise

    def observe(self, packages):
        if packages:
            value = json.loads(self.at('/run/a5-2x/foundation-status.json').read_bytes())
            versions = {key: row['version'] for key, row in packages.items()}
            if value != {'protocol': 2, 'ready': True, 'packages': versions}:
                raise RuntimeError('Foundation boot status differs')
            if not self.service.active('a5-foundation'):
                raise RuntimeError('Foundation boot unit is inactive')
        generation = self.service.native.service_generation()
        status = self.service.native.sdk_idle_status()
        if not status['ok'] or not all(len(rows) == 1 and rows[0][1] for rows in generation.values()):
            raise RuntimeError('original services are not healthy')
        if self.service.native.service_generation() != generation:
            raise RuntimeError('camera process generation changed during check')
        for name in generation:
            entries = mapped(self.at, generation, name)
            loaded = {path: inode for path, inode in entries.items() if path.startswith(f'/{BASE}/')}
            library = None
            if 'photo-enhance' in packages:
                library = f'/{BASE}/{PHOTO_MAPS[name]}'
            elif name in GUI_NAMES and ('a5CLI' in packages or
                    tuple(map(int, packages.get('foundation', {}).get('version', '0.0.0').split('.'))) >= (0, 4, 2)):
                library = SHARED_GUI
            want = {library: str(self.at(library).stat().st_ino)} if library else {}
            if name in GUI_NAMES and 'devtools-ui' in packages:
                extension = '/' + DEVTOOLS_LIB
                want[extension] = str(self.at(extension).stat().st_ino)
            if loaded != want:
                raise RuntimeError(f'module mappings differ for {name}: {sorted(loaded)}')
        photo_active = 'photo-enhance' in packages
        if photo_active:
            marker = self.at('/run/a5-2x/enabled')
            state = self.at('/run/a5-2x/camera-status.json')
            if not (self.service.active('a5-photo-watch') and marker.is_file()
                    and state.is_file() and json.loads(state.read_bytes()).get('mode') == status['mode']):
                raise RuntimeError('photo guard has not published fresh camera state')
        return {'boot_id': self.service.native.current_boot_id(), 'generation': generation,
                'sdk': status, 'foundation': bool(packages), 'a5CLI': 'a5CLI' in packages,
                'photo_enhance': photo_active}

    def boot(self, packages):
        if self.warm_reload is None:
            return self.start_target(packages)
        manager=self.warm_reload
        try:
            if not manager.armed:
                manager.start()
            manager.check_entry()
            response=self.start_target(packages)
            self.wait_power(response['generation'],packages,manager)
            response['power_ready']=True
            response['warm_reload']=manager.verify(response['generation'])
            return response
        finally:
            manager.close()

    def wait_power(self,generation,packages,manager):
        from warm_reload import READINESS_SECONDS, WarmReceiptPending
        # Service/maps readiness can precede the OEM GUI's delayed startup query.
        # Await that exact receipt first; only then start the stable power window.
        receipt_deadline=time.monotonic()+15
        while True:
            observed=self.observe(packages)
            if observed['generation']!=generation:
                raise RuntimeError('GUI generation changed before power readiness')
            try:
                manager.verify(generation)
                break
            except WarmReceiptPending:
                if time.monotonic()>=receipt_deadline:
                    raise RuntimeError('GUI warm-start receipt timed out')
                time.sleep(.2)
        started=time.monotonic()
        while time.monotonic()-started<READINESS_SECONDS:
            observed=self.observe(packages)
            if observed['generation']!=generation:
                raise RuntimeError('GUI generation changed during power readiness')
            manager.verify(generation)
            manager.display_ready(generation)
            time.sleep(.4)

    def start_target(self, packages):
        self.service.command('systemctl', 'daemon-reload')
        if packages:
            self.service.command('systemctl', 'start', 'a5-foundation')
        else:
            for name in RUNTIME_MARKERS:
                self.at('/run/a5-2x').joinpath(name).unlink(missing_ok=True)
        if 'photo-enhance' in packages:
            self.start_photo_services()
        else:
            self.service.start_services(False, '1')
        return self.wait_health(packages)

    def start_photo_services(self):
        for name in ('qmmf-server', 'dji_camera3', 'gui', 'sub_gui', 'a5-photo-watch'):
            if self.service.active(name):
                raise RuntimeError(f'{name} was already active before the photo restart')
        self.service.command('systemctl', 'start', 'qmmf-server')
        self.service.command('systemctl', 'start', 'dji_camera3')
        deadline = time.monotonic() + 20
        while not self.service.native.sdk_ready():
            if time.monotonic() > deadline:
                raise RuntimeError('photo SDK readiness timeout')
            time.sleep(.25)
        self.service.command('systemctl', 'start', 'gui', 'sub_gui')
        self.at('/run/a5-2x/maintenance').unlink(missing_ok=True)
        self.service.command('systemctl', 'start', 'a5-photo-watch')

    def front_gui_healthy(self, generation):
        """Front GUI must reach a mounted page, not just stay at GUI_READY.

        A package operation can reboot the camera while the front GUI is still
        bringing up its session.  The process then remains alive at
        GUI_READY/GUI_SHOW_SLOT with no GUI_PAGE, leaving liveview-only and
        blocking touch.  Treat that as a recoverable service-startup failure.
        """
        rows = generation.get('dji_gui_on_disp1', ())
        if len(rows) != 1 or not rows[0][0]:
            return False
        pid = str(rows[0][0]).encode()
        try:
            with self.at('/run/a5-2x/gui.log').open('rb') as log:
                log.seek(max(0, os.fstat(log.fileno()).st_size - 512 * 1024))
                lines = log.read(512 * 1024).splitlines()
        except OSError:
            return False
        prefix = b'pid=' + pid + b' '
        for line in reversed(lines):
            if prefix not in line:
                continue
            if b' GUI_PAGE ' in line or b' GUI_SUPPORT ' in line:
                return True
            if b' GUI_READY ' in line:
                return False
        return False

    def ensure_front_gui(self, generation):
        if self.front_gui_healthy(generation):
            return generation
        self.service.command('systemctl', 'restart', 'sub_gui.service', timeout=20)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            current = self.service.native.service_generation()
            if self.front_gui_healthy(current):
                return current
            time.sleep(.25)
        raise RuntimeError('front GUI did not reach a mounted page after restart')

    def wait_health(self, packages):
        deadline = time.monotonic() + 15
        while True:
            try:
                result = self.observe(packages)
                if not packages:
                    # Unmanaged/stock target: the OEM front GUI only mounts its
                    # page after the display-ready phase that runs after
                    # start_target, which can be minutes after the service
                    # restart (observed 2026-12-07: sub_gui reached GUI_PAGE long
                    # after a 15 s window).  Commit the stock state on the core
                    # service/SDK gate instead of failing a successful uninstall.
                    return result
                self.ensure_front_gui(result['generation'])
                return self.observe(packages)
            except (OSError, RuntimeError) as error:
                if time.monotonic() > deadline:
                    raise RuntimeError('health timeout: ' + str(error)) from error
                time.sleep(.25)

    @contextmanager
    def writable(self):
        readonly = self.service.readonly_system()
        with self.service.writable_system({'system_changes': True, 'system_readonly': readonly}):
            yield

    def parking(self):
        return json.loads(self.park_record.read_bytes())

    def write_parking(self, data):
        durable_write(self.park_record, File((json.dumps(data, sort_keys=True) + '\n').encode(), 0o600))

    def legacy_manifest(self):
        path = self.at(f'/{BASE}/manifest.json')
        manifest = json.loads(path.read_bytes())
        if manifest.get('schema') != 'a5-standalone-2x-v1':
            raise RuntimeError('unexpected legacy manifest schema')
        repairs = {}
        for group in ('verified_files', 'persistent_units'):
            for name, expected in manifest[group].items():
                entry = self.at(name)
                if entry.resolve(strict=True) != entry or not identify_file(entry).get('sha256'):
                    raise RuntimeError(f'invalid original manifest entry: {name}')
                observed = digest(entry, 'md5')
                if observed != expected:
                    if group != 'verified_files' or name not in LEGACY_LUT_PINS:
                        raise RuntimeError(f'legacy pin mismatch outside user LUT assets: {name}')
                    repairs[name] = {'old': expected, 'actual': observed, 'sha256': digest(entry)}
        return manifest, repairs

    def restore_legacy_manifest(self, info):
        manifest_file = self.at(f'/{BASE}/manifest.json')
        original = current(self.stage / 'legacy-manifest.original.json')
        if original is None or hashlib.sha256(original.data).hexdigest() != info['manifest_sha256']:
            raise RuntimeError('original rc.27 manifest backup differs')
        native = json.loads(original.data)
        for name, row in info.get('lut_pin_repairs', {}).items():
            if (name not in LEGACY_LUT_PINS or native['verified_files'].get(name) != row['old']
                    or digest(self.at(name)) != row['sha256'] or digest(self.at(name), 'md5') != row['actual']):
                raise RuntimeError(f'rc.27 LUT assets differ from the parked bytes: {name}')
            native['verified_files'][name] = row['actual']
        repaired = (File((json.dumps(native, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode(),
                         original.mode) if info.get('lut_pin_repairs') else original)
        live = current(manifest_file)
        if live != original and live != repaired:
            raise RuntimeError('rc.27 manifest changed outside acceptance')
        if live != repaired:
            durable_write(manifest_file, repaired)
        return hashlib.sha256(repaired.data).hexdigest()

    def park(self):
        with self.lock():
            self.verify_profile()
            if present(self.park_record) or self.pending.exists() or present(self.at(STATE)):
                raise RuntimeError('existing acceptance state; use explicit recovery')
            before = self.service.native.preflight_idle()
            if not self.service.maps_ok(before['generation'], True):
                raise RuntimeError('rc.27 runtime maps do not match manifest')
            if self.service.native.owned_stock_inventory():
                raise RuntimeError('unexpected legacy stock runtime overrides')
            manifest, repairs = self.legacy_manifest()
            if (set(manifest['persistent_units']) != OLD_UNITS or manifest.get('enable_links') != OLD_LINKS):
                raise RuntimeError('unexpected rc.27 service layout')
            release = json.loads(self.at(f'/{BASE}/open-release.json').read_bytes())
            if not release.get('version', '').endswith('-rc.27'):
                raise RuntimeError(f'unexpected legacy version: {release.get("version")}')
            for name, target in OLD_LINKS.items():
                link = self.at(name)
                if not link.is_symlink() or link.resolve(strict=True) != self.at(target):
                    raise RuntimeError(f'legacy enable link differs: {link.name}')
            token = self.stage.name.rsplit('.', 1)[1]
            rows = []
            for name in (*sorted(OLD_LINKS), *sorted(OLD_UNITS), *OLD_ROOTS):
                path = self.at(name)
                if not present(path) and name == OLD_ROOTS[1]:
                    continue
                alias = path.with_name(path.name + '.a5-park-' + token)
                if present(alias):
                    raise RuntimeError(f'previous parking alias: {alias.name}')
                rows.append({'path': name, 'alias': str(alias.relative_to(self.root)),
                             'before': identify_file(path)})
            zoom_path = self.at('/run/a5-2x/zoom')
            zoom = '2' if zoom_path.is_file() and zoom_path.read_bytes().strip() == b'2' else '1'
            original = current(self.at(f'/{BASE}/manifest.json'))
            info = {'phase': 'prepared', 'rows': rows, 'zoom': zoom, 'lut_pin_repairs': repairs,
                    'manifest_sha256': hashlib.sha256(original.data).hexdigest()}
            self.service.prepare_idle_aod_exit(before['generation'])
            durable_write(self.stage / 'legacy-manifest.original.json', original)
            self.write_parking(info)
            with self.writable():
                try:
                    self.service.stop_services()
                    for row in rows:
                        if row['path'] in OLD_ROOTS:
                            row['before'] = tree_identity(self.at(row['path']))
                    self.write_parking(info)
                    for row in rows:
                        rename_verified(self.at(row['path']), self.at(row['alias']), row['before'])
                    run = self.at('/run/a5-2x')
                    runtime_archive = run.with_name('a5-2x.legacy-' + token)
                    if present(runtime_archive):
                        raise RuntimeError('occupied old runtime staging path')
                    if present(run):
                        run.rename(runtime_archive)
                    self.service.private_directory(run, create=True)
                    result = self.boot({})
                except Exception:
                    self.restore_locked(info)
                    raise
                self.write_parking({**info, 'phase': 'parked'})
                return {'phase': 'parked', 'before': before, 'health': result}

    def restore_locked(self, info):
        if present(self.at(STATE)) or self.pending.exists() or any(
                present(self.at(name)) for name in ALLOWED if name.startswith(UNITS)):
            raise RuntimeError('remove candidate completely before restoring rc.27')
        # Validate all destinations before changing any. The same routine can
        # finish a partial park or a restore interrupted after a rename.
        aliases = []
        for row in info['rows']:
            original, alias = self.at(row['path']), self.at(row['alias'])
            if present(alias):
                if not matches_identity(alias, row['before']):
                    raise RuntimeError(f'parked file changed: {alias.name}')
                if present(original) and row['path'] not in OLD_ROOTS:
                    raise RuntimeError(f'legacy destination occupied: {original.name}')
                aliases.append((row, original, alias))
            elif not present(original) or not matches_identity(original, row['before']):
                raise RuntimeError(f'legacy file missing: {original.name}')
        self.quiesce(check_idle=False)
        for row, original, alias in reversed(aliases):
            if present(original):
                saved = original.with_name(original.name + '.a5-test-' + self.stage.name.rsplit('.', 1)[1])
                if not original.is_dir() or original.is_symlink():
                    raise RuntimeError('candidate data destination is not a directory')
                # The inactive candidate may retain settings and a catalog.
                # Keep that entire directory intact away from the active path.
                for managed in ALLOWED:
                    if present(self.at(managed)):
                        raise RuntimeError(f'candidate package file remains: {managed}')
                rename_verified(original, saved, identify_file(original))
            rename_verified(alias, original, row['before'])
        repaired_sha = self.restore_legacy_manifest(info)
        self.service.native.validate()
        self.service.start_services(True, info['zoom'])
        observed = self.service.native.preflight_idle()
        if not self.service.maps_ok(observed['generation'], True):
            raise RuntimeError('restored rc.27 module mapping differs')
        self.write_parking({**info, 'phase': 'restored', 'restored_manifest_sha256': repaired_sha})
        return {'phase': 'restored', 'health': observed,
                'restored_manifest_sha256': repaired_sha, 'lut_pins_repaired': sorted(info['lut_pin_repairs'])}

    def restore(self):
        with self.lock(), self.writable():
            return self.restore_locked(self.parking())


def main():
    # These support modules are the previously verified camera maintenance
    # implementation, staged explicitly by the local acceptance operator.
    import lifecycle_device as services

    stage = Path(__file__).resolve().parent
    if os.geteuid() != 0 or not STAGE_RE.fullmatch(str(stage)):
        raise SystemExit('use the private, already-rooted camera acceptance stage')
    services.private_directory(stage)
    device = CameraDevice(stage, services)
    device.verify_profile()
    operation = sys.argv[1]
    if operation == 'park':
        result = device.park()
    elif operation == 'restore':
        result = device.restore()
    else:
        if device.parking()['phase'] != 'parked':
            raise RuntimeError('verified rc.27 parking is required')
        if operation == 'status':
            result = device.wait_health(read_state(device.root))
        else:
            with device.writable():
                if operation in ('install', 'install-photo'):
                    photo = operation == 'install-photo'
                    archives = [p for p in sorted(stage.glob('*.tar.gz'))
                                if p.name.startswith('a5-photo-enhance-') == photo]
                    result = device.change(install=archives)
                elif operation == 'uninstall-photo':
                    result = device.change(remove=['photo-enhance'])
                elif operation == 'uninstall':
                    result = device.change(remove=['a5CLI', 'foundation'])
                elif operation == 'recover':
                    result = device.recover()
                else:
                    raise ValueError('unknown action')
    return result


if __name__ == '__main__':
    stage = Path(__file__).resolve().parent
    if os.geteuid() != 0 or not STAGE_RE.fullmatch(str(stage)):
        raise SystemExit('invalid acceptance stage')
    request = sys.argv[2]
    if not re.fullmatch(r'[a-f0-9]{12}', request):
        raise SystemExit('invalid receipt identifier')
    receipt = stage / ('receipt-' + request + '.json')
    try:
        result = {'ok': True, 'action': sys.argv[1], 'result': main()}
    except Exception as error:
        result = {'ok': False, 'action': sys.argv[1], 'error': str(error)}
    durable_write(receipt, File((json.dumps(result, sort_keys=True) + '\n').encode(), 0o600))
    print(json.dumps(result, sort_keys=True), flush=True)
    if not result['ok']:
        sys.exit(1)
