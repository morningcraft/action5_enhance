#!/usr/bin/env python3
"""Build the two local-review packages from their own source tree."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'foundation/host'))
from packages import BASE, CLI, FOUNDATION, PROFILE, build_archive, json_bytes
from file_transaction import File

RUNTIME = ROOT / 'foundation/runtime'
CLI_SOURCE = ROOT / 'capabilities/a5CLI'
VERSION = '0.4.0'


def payload(layout, sources):
    return {path: File(sources[path], mode) for path, mode in layout.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zig', default='zig')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    zig_version = subprocess.check_output([args.zig, 'version'], text=True).strip()
    if zig_version != '0.16.0':
        raise SystemExit('Zig 0.16.0 is required for this build')
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='a5-build-') as folder:
        output = Path(folder)
        gui = output / 'liba5_gui_scene.so'
        screen = output / 'c5_screen_capture'
        subprocess.run([args.zig, 'cc', '-target', 'aarch64-linux-gnu', '-shared', '-fPIC',
                        '-O2', '-g0', '-Wl,--strip-debug', '-mbranch-protection=standard',
                        '-Wall', '-Wextra', '-Werror', '-fvisibility=hidden',
                        str(RUNTIME / 'gui_scene.c'), str(RUNTIME / 'scene.c'),
                        '-ldl', '-pthread', '-o', str(gui)], check=True)
        subprocess.run([args.zig, 'cc', '-target', 'aarch64-linux-musl', '-O2', '-static', '-s',
                        '-Wall', '-Wextra', '-Werror', str(CLI_SOURCE / 'c5_screen_capture.c'),
                        '-o', str(screen)], check=True)
        files = {}
        for name in FOUNDATION:
            source = Path(name).name
            files[name] = (gui if source == gui.name else RUNTIME / source).read_bytes()
        foundation = payload(FOUNDATION, files)
        files = {}
        for name in CLI:
            source = Path(name).name
            if name == f'{BASE}/c5':
                files[name] = b'#!/bin/sh\nexec "$(dirname "$0")/a5CLI/a5CLI" "$@"\n'
            elif name in {f'{BASE}/bin/c5', f'{BASE}/bin/a5cli'}:
                files[name] = b'#!/bin/sh\nexec "$(dirname "$0")/../a5CLI/a5CLI" "$@"\n'
            else:
                files[name] = (screen if source == screen.name else CLI_SOURCE / source).read_bytes()
        cli = payload(CLI, files)
        artifacts = {}
        for package, entries in (('foundation', foundation), ('a5CLI', cli)):
            label = 'a5-foundation' if package == 'foundation' else 'a5CLI'
            name = f'{label}-{VERSION}-{PROFILE}.tar.gz'
            archive = args.output / name
            build_archive(archive, package, VERSION, entries)
            artifacts[name] = hashlib.sha256(archive.read_bytes()).hexdigest()
        (args.output / 'build.json').write_bytes(json_bytes({
            'channel': 'local-review', 'protocol': 2, 'profile': PROFILE,
            'zig': zig_version, 'artifacts': artifacts,
        }))
        print(json_bytes(artifacts).decode(), end='')


if __name__ == '__main__':
    main()
