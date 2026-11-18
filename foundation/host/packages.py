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

FOUNDATION = {
    f'{BASE}/foundation/{name}': mode for name, mode in {
        'boot.py': 0o644, 'profile.json': 0o644, 'liba5_gui_scene.so': 0o644,
    }.items()
}
FOUNDATION.update({
    f'{UNITS}/{name}': 0o644 for name in ('a5-foundation.service',
        'gui.service.d/91-a5-foundation.conf', 'sub_gui.service.d/91-a5-foundation.conf')
})
CLI = {
    f'{BASE}/a5CLI/{name}': mode for name, mode in {
        'a5CLI': 0o755, 'c5_status.sh': 0o755,
        'c5_diagnostics.py': 0o644, 'c5_ui_scene.py': 0o644, 'c5_touch.py': 0o644,
        'c5_camera_control.py': 0o644, 'c5_power.py': 0o644, 'c5_screen_capture': 0o755,
    }.items()
}
CLI.update({f'{BASE}/{name}': 0o755 for name in ('c5', 'bin/a5cli', 'bin/c5')})
LAYOUTS = {'foundation': FOUNDATION, 'a5CLI': CLI}
REQUIRES = {'foundation': {}, 'a5CLI': {'foundation': '>=0.4.0,<0.5.0'}}


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def describe(package, version, payload):
    if package not in LAYOUTS or not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError('invalid package identity')
    if {name: entry.mode for name, entry in payload.items()} != LAYOUTS[package]:
        raise ValueError(f'unexpected or missing file for {package}')
    return {'id': package, 'version': version, 'schema': 2, 'protocol': 2, 'profile': PROFILE,
            'kind': 'foundation' if package == 'foundation' else 'capability',
            'requires': REQUIRES[package], 'channel': 'local-review',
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
        allowed = {'manifest.json', *FOUNDATION, *CLI}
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
