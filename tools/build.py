#!/usr/bin/env python3
"""Build the four local-review packages from their own source tree."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'foundation/host'))
from packages import BASE, CLI, DEVTOOLS, DEVTOOLS_LIB, FOUNDATION, PHOTO, PHOTO_FILES, PHOTO_BINARIES, PROFILE, build_archive, json_bytes, layout_for
from file_transaction import File

RUNTIME = ROOT / 'foundation/runtime'
CLI_SOURCE = ROOT / 'capabilities/a5CLI'
PHOTO_SOURCE = ROOT / 'capabilities/photo-enhance'
VERSIONS = {'foundation': '0.5.3', 'a5CLI': '0.5.2', 'photo-enhance': '0.5.2', 'devtools-ui': '0.5.2'}
FOUNDATION_DROPINS = {'qmmf-server': 'qmmf', 'dji_camera3': 'camera', 'gui': 'gui', 'sub_gui': 'subgui'}


def payload(layout, sources):
    return {path: File(sources[path], mode) for path, mode in layout.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zig', default='zig')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/closeout-packages')
    args = parser.parse_args()
    zig_version = subprocess.check_output([args.zig, 'version'], text=True).strip()
    if zig_version != '0.16.0':
        raise SystemExit('Zig 0.16.0 is required for this build')
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='a5-build-') as folder:
        output = Path(folder)
        gui = output / 'liba5_gui_scene.so'
        screen = output / 'c5_screen_capture'
        policy = output / 'liba5_capability_policy.so'
        slots = output / 'liba5_foundation_slots.so'
        subprocess.run([args.zig, 'cc', '-target', 'aarch64-linux-gnu', '-shared', '-fPIC',
                        '-O2', '-g0', '-Wl,--strip-debug', '-mbranch-protection=standard',
                        '-Wall', '-Wextra', '-Werror', '-fvisibility=hidden',
                        str(RUNTIME / 'gui_scene.c'), str(RUNTIME / 'scene.c'), str(RUNTIME / 'engineering_gate.c'),
                        '-ldl', '-pthread', '-o', str(gui)], check=True)
        for source, target in ((RUNTIME / 'capability_policy.c', policy),
                               (RUNTIME / 'capability_client.c', slots)):
            subprocess.run([args.zig, 'cc', '-target', 'aarch64-linux-gnu', '-shared', '-fPIC',
                            '-O2', '-g0', '-Wl,--strip-debug', '-mbranch-protection=standard',
                            '-Wall', '-Wextra', '-Werror',
                            '-I', str(ROOT / 'foundation/sdk/include'), str(source),
                            *([str(RUNTIME/'capability_adapters.c')] if target==slots else []),
                            '-ldl', '-pthread', '-o', str(target)], check=True)
        subprocess.run([args.zig, 'cc', '-target', 'aarch64-linux-musl', '-O2', '-static', '-s',
                        '-Wall', '-Wextra', '-Werror', str(CLI_SOURCE / 'c5_screen_capture.c'),
                        '-o', str(screen)], check=True)
        files = {}
        for name in FOUNDATION:
            source = Path(name).name
            if source == '91-a5-foundation.conf':
                role = Path(name).parent.name.removesuffix('.service.d')
                source = f'service-{FOUNDATION_DROPINS[role]}.conf'
            generated = {gui.name: gui, policy.name: policy, slots.name: slots,'release-policy-public.pem':ROOT/'release/keys/action5-release-ed25519-v1.pub.pem'}
            files[name] = (generated.get(source, RUNTIME / source)).read_bytes()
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
        image = PHOTO_SOURCE / 'standalone_2x'
        zig = subprocess.check_output(['which', args.zig], text=True).strip()
        env = {**os.environ, 'ZIG': zig, 'A5_STRIP_DEBUG': '1'}
        subprocess.run(['bash', str(image / 'build.sh'), str(output)], check=True, env=env)
        subprocess.run(['bash', str(image / 'startup_ready/build.sh'),
                        str(output / 'qmmf_recorder_ready')], check=True, env=env)
        photo_inputs = {f'{BASE}/{key}': (PHOTO_SOURCE / value).read_bytes()
                        for key, value in PHOTO_FILES.items()}
        photo_inputs.update({f'{BASE}/{key}': (output / key).read_bytes() for key in PHOTO_BINARIES})
        photo_inputs[f'{BASE}/preview-detail.enabled'] = b'a5-preview-detail-v1\n'
        photo_layout = layout_for('photo-enhance', VERSIONS['photo-enhance'])
        if f'{BASE}/crop_dng_2x.py' in photo_layout:
            photo_inputs[f'{BASE}/crop_dng_2x.py'] = (PHOTO_SOURCE / 'standalone_2x/crop_dng_2x.py').read_bytes()
        photo = payload(photo_layout, photo_inputs)
        developer_library = output / 'liba5_devtools_gui.so'
        subprocess.run([args.zig, 'cc', '-target', 'aarch64-linux-gnu', '-shared', '-fPIC',
                        '-O2', '-g0', '-Wl,--strip-debug', '-mbranch-protection=standard',
                        '-Wall', '-Wextra', '-Werror', '-fvisibility=hidden', '-I', str(RUNTIME),
                        str(ROOT / 'capabilities/devtools-ui/engineering_controls.c'),
                        '-ldl', '-o', str(developer_library)], check=True)
        devtools = payload(DEVTOOLS, {DEVTOOLS_LIB: developer_library.read_bytes()})
        artifacts = {}
        for package, entries in (('foundation', foundation), ('a5CLI', cli), ('photo-enhance', photo), ('devtools-ui', devtools)):
            label = package if package == 'a5CLI' else 'a5-' + package
            name = f'{label}-{VERSIONS[package]}-{PROFILE}.tar.gz'
            archive = args.output / name
            build_archive(archive, package, VERSIONS[package], entries)
            artifacts[name] = hashlib.sha256(archive.read_bytes()).hexdigest()
        (args.output / 'build.json').write_bytes(json_bytes({
            'channel': 'local-review', 'protocol': 2, 'profile': PROFILE,
            'zig': zig_version, 'artifacts': artifacts,
        }))
        print(json_bytes(artifacts).decode(), end='')


if __name__ == '__main__':
    main()
