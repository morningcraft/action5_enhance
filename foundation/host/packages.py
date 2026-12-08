"""Protocol 2 package layout and checked, deterministic archives."""
import gzip
import io
import json
import re
import tarfile
from pathlib import Path

from file_transaction import File

BASE = 'data/local/a5-2x'
UNITS = 'usr/lib/systemd/system'
STATE = f'{BASE}/active-packages.json'
PROFILE = 'ac204-b4deabe-5.15.123-ab602'
VERSION = re.compile(r'(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})')
MAX_MEMBER = 4 * 1024 * 1024
MAX_ARCHIVE = 16 * 1024 * 1024

# Kept byte-for-byte as the shipped 0.4.x Foundation layout.  Do not add SD3
# runtime files here: old signed archives must remain independently loadable.
FOUNDATION_LEGACY = {
    f'{BASE}/foundation/{name}': mode for name, mode in {
        'boot.py': 0o644, 'profile.json': 0o644, 'liba5_gui_scene.so': 0o644, 'launch.sh': 0o644,
    }.items()
}
FOUNDATION_LEGACY.update({
    f'{UNITS}/{name}': 0o644 for name in ('a5-foundation.service', 'a5-photo-watch.service',
        *(f'{role}.service.d/91-a5-foundation.conf' for role in ('qmmf-server', 'dji_camera3', 'gui', 'sub_gui')))
})
FOUNDATION_050 = {
    **FOUNDATION_LEGACY,
    **{f'{BASE}/foundation/{name}': 0o644 for name in (
        'capability_manifest.py', 'capability_crypto.py', 'capability_worker.py',
        'capability_slots.py', 'capability_broker.py', 'capability_service.py',
        'liba5_capability_policy.so', 'liba5_foundation_slots.so',
    )},
    f'{UNITS}/a5-native-slots.service': 0o644,
}
FOUNDATION_051 = {**FOUNDATION_050, **{f'{BASE}/foundation/{name}':0o644 for name in (
    'capability_gui.py','capability_command.py','native-adapters.json')}}

FOUNDATION={**FOUNDATION_051,**{f'{BASE}/foundation/{name}':0o644 for name in ('capability_renderer.py','preview_session.py','release-policy-public.pem')}}

CLI_LEGACY = {
    f'{BASE}/a5CLI/{name}': mode for name, mode in {
        'a5CLI': 0o755, 'c5_status.sh': 0o755,
        'c5_diagnostics.py': 0o644, 'c5_ui_scene.py': 0o644, 'c5_touch.py': 0o644,
        'c5_camera_control.py': 0o644, 'c5_power.py': 0o644, 'c5_screen_capture': 0o755,
    }.items()
}
CLI_LEGACY.update({f'{BASE}/{name}': 0o755 for name in ('c5', 'bin/a5cli', 'bin/c5')})

# 0.4.1 adds the reviewed UI-action helper; 0.4.0 archives must remain
# independently loadable.  Historical 0.5.x CLI payloads stay on the legacy
# layout until a new package version explicitly adds a layout branch.
CLI_041 = {**CLI_LEGACY, f'{BASE}/a5CLI/c5_ui_control.py': 0o644}
CLI = CLI_LEGACY
PHOTO_FILES = {
    'photo_boot.py': 'photo_boot.py',
    'lut_catalog.py': 'lut_catalog/catalog.py',
    'compile_cube.py': 'photo_lut/compile_cube.py',
    'input_profiles.py': 'lut_catalog/input_profiles.py',
    'video_guard.py': 'video_lut/video_guard.py',
    **{name: f'standalone_2x/{name}' for name in (
        'encode_frame.py', 'index_snapshot.py', 'guard.py', 'guard_status.py', 'guard_recovery.py',
        'startup_gate.py', 'startup_recovery.py', 'startup_power_state.py', 'catalog_scan_service.py')},
}
PHOTO_BINARIES = ('liba5_2x_native.so', 'liba5_2x_camera.so', 'liba5_2x_gui.so',
                  'libphoto_lut.so', 'qmmf_recorder_ready')
PHOTO = {f'{BASE}/{name}': 0o644 for name in (*PHOTO_FILES, *PHOTO_BINARIES)}
PHOTO[f'{BASE}/qmmf_recorder_ready'] = 0o755
PHOTO[f'{BASE}/preview-detail.enabled'] = 0o644
# 0.4.14 adds the post-write DNG 2x cropper.  Older archives keep the
# historical PHOTO layout so already-installed 0.4.4/0.4.13 remain loadable.
PHOTO_0414 = {**PHOTO, f'{BASE}/crop_dng_2x.py': 0o644}
DEVTOOLS_LIB = f'{BASE}/devtools-ui/liba5_devtools_gui.so'
DEVTOOLS_SETTING = f'{BASE}/devtools-ui/show-engineering-ui'
DEVTOOLS = {DEVTOOLS_LIB: 0o644}
LAYOUTS = {'foundation': FOUNDATION, 'a5CLI': CLI_041, 'photo-enhance': PHOTO,
           'devtools-ui': DEVTOOLS}
ALL_LAYOUTS = {
    'foundation': {**FOUNDATION_LEGACY, **FOUNDATION},
    'a5CLI': {**CLI_LEGACY, **CLI_041},
    'photo-enhance': {**PHOTO, **PHOTO_0414},
    'devtools-ui': DEVTOOLS,
}
REQUIRES = {'foundation': {}, 'a5CLI': {'foundation': '>=0.5.1,<0.6.0'},
            'photo-enhance': {'foundation': '>=0.5.1,<0.6.0'},
            'devtools-ui': {'foundation': '>=0.5.1,<0.6.0'}}
LEGACY_REQUIRES = {'foundation': {}, 'a5CLI': {'foundation': '>=0.4.0,<0.5.0'},
                   'photo-enhance': {'foundation': '>=0.4.1,<0.5.0'},
                   'devtools-ui': {'foundation': '>=0.4.2,<0.5.0'}}


def version_tuple(version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError('invalid package identity')
    return tuple(map(int, version.split('.')))


def layout_for(package, version):
    version = version_tuple(version)
    if package not in LAYOUTS:
        raise ValueError('invalid package identity')
    if package != 'foundation':
        if package == 'a5CLI':
            if version < (0, 4, 1):
                return CLI_LEGACY
            if version == (0, 4, 1):
                return CLI_041
            # Preserve historical 0.5.x CLI archives until a new capability
            # package explicitly introduces another layout.
            return CLI_LEGACY
        if package == 'photo-enhance' and version >= (0, 4, 14):
            return PHOTO_0414
        return LAYOUTS[package]
    if version < (0, 5, 0):
        return FOUNDATION_LEGACY
    if version == (0,5,0):
        return FOUNDATION_050
    if version == (0,5,1):
        return FOUNDATION_051
    if version < (0, 6, 0):
        return FOUNDATION
    raise ValueError('unsupported Foundation layout version')


def requires_for(package, version):
    version = version_tuple(version)
    if package not in LAYOUTS:
        raise ValueError('invalid package identity')
    if version < (0, 5, 0):
        return LEGACY_REQUIRES[package]
    if version == (0,5,0):
        return {} if package=='foundation' else {'foundation':'>=0.5.0,<0.6.0'}
    if version >= (0,5,2) and version < (0,6,0):return {} if package=='foundation' else {'foundation':'>=0.5.2,<0.6.0'}
    if version < (0, 6, 0):
        return REQUIRES[package]
    raise ValueError('unsupported package dependency version')



def json_bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def describe(package, version, payload):
    layout = layout_for(package, version)
    if {name: entry.mode for name, entry in payload.items()} != layout:
        raise ValueError(f'unexpected or missing file for {package}')
    return {'id': package, 'version': version, 'schema': 2, 'protocol': 2, 'profile': PROFILE,
            'kind': 'foundation' if package == 'foundation' else 'capability',
            'requires': requires_for(package, version), 'channel': 'local-review',
            'files': [{'path': name, **entry.pin()} for name, entry in sorted(payload.items())]}


def build_archive(output, package, version, payload):
    manifest = describe(package, version, payload)
    with Path(output).open('wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode='w', format=tarfile.USTAR_FORMAT) as archive:
            entries = {'manifest.json': File(json_bytes(manifest)), **payload}
            for name, file in sorted(entries.items()):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(file.data), file.mode
                archive.addfile(info, io.BytesIO(file.data))
    return manifest


def load_archive(filename):
    filename = Path(filename)
    if not filename.is_file() or filename.stat().st_size > MAX_ARCHIVE:
        raise ValueError('missing or oversized archive')
    entries = {}
    with tarfile.open(filename, mode='r|gz') as archive:
        allowed = {'manifest.json', *(name for layout in ALL_LAYOUTS.values() for name in layout)}
        for row in archive:
            if (not row.isfile() or row.name not in allowed or row.name in entries
                    or not 0 <= row.size <= MAX_MEMBER):
                raise ValueError(f'invalid archive entry: {row.name}')
            with archive.extractfile(row) as source:
                entries[row.name] = File(source.read(), row.mode)
    raw = entries.pop('manifest.json', None)
    if raw is None or raw.mode != 0o644:
        raise ValueError('missing manifest')
    manifest = json.loads(raw.data)
    if not isinstance(manifest, dict):
        raise ValueError('invalid manifest')
    expected = describe(manifest.get('id'), manifest.get('version'), entries)
    if raw.data != json_bytes(expected):
        raise ValueError('manifest or SHA-256 mismatch')
    return manifest, entries
