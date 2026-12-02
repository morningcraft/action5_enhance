#!/usr/bin/env python3
"""Run one acceptance action on the explicitly selected, already-rooted experiment camera."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[1]
STAGE = re.compile(r'/data/local/a5-foundation-test\.[a-f0-9]{16}\Z')
PRODUCT = 'OsmoAction5pro_SN:0123ABCD'
ENV = {**os.environ, 'ADB_LIBUSB': '0'}


def run(arguments, timeout=12):
    result = subprocess.run(arguments, capture_output=True, timeout=timeout, env=ENV)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[-600:] or
                           result.stdout.decode(errors='replace')[-600:])
    return result.stdout


def select(nodes, listing):
    usable = [node for node in nodes if (node.get('USB Product Name'), node.get('idVendor'),
              node.get('idProduct')) == (PRODUCT, 11427, 37)]
    if len(usable) != 1:
        raise RuntimeError('experiment camera USB identity unavailable or ambiguous')
    location = usable[0]['locationID']
    matches = []
    for line in listing.splitlines():
        words = line.split()
        if (len(words) >= 4 and words[1] == 'device' and 'product:qcs8550_ac204' in words):
            for word in words:
                if word in (f'usb:{location}', f'usb:{location}X'):
                    matches.extend(w.split(':')[1] for w in words if re.fullmatch(r'transport_id:[1-9]\d*', w))
    if len(matches) != 1:
        raise RuntimeError('no unique native ADB transport for experiment camera')
    return matches[0]


def target():
    server = run(['adb', 'server-status']).decode()
    if 'usb_backend: NATIVE' not in server:
        raise RuntimeError('ADB is not using the native USB backend')
    raw = run(['/usr/sbin/ioreg', '-a', '-p', 'IOUSB', '-r', '-c', 'IOUSBHostDevice', '-d1'])
    try:
        nodes = plistlib.loads(raw)
    except plistlib.InvalidFileException as error:
        raise RuntimeError('USB enumeration is still in progress') from error
    return select(nodes, run(['adb', 'devices', '-l']).decode())


def adb(transport, *parameters, timeout=12):
    return run(['adb', '-t', transport, *parameters], timeout)


def shell(transport, *args, timeout=12):
    return adb(transport, 'shell', shlex.join(args), timeout=timeout).decode().strip()


def setup(legacy, artifacts):
    transport = target()
    if shell(transport, 'id', '-u') != '0':
        raise RuntimeError('expected existing Root ADB')
    stage = '/data/local/a5-foundation-test.' + secrets.token_hex(8)
    shell(transport, 'mkdir', '-m', '700', stage)
    open_tool = legacy / 'open_tool'
    core = REPO / 'foundation/host'
    inputs = {name: core / name for name in ('camera_lifecycle.py', 'file_transaction.py', 'lifecycle.py', 'packages.py')}
    inputs.update({'lifecycle_device.py': open_tool / 'lifecycle_device.py',
                   'release_layout.py': open_tool / 'release_layout.py',
                   'service_cycle.py': legacy / 'video_lut/trial_service_cycle.py',
                   'target-profile.json': REPO / 'foundation/runtime/profile.json'})
    for package in artifacts.glob('*.tar.gz'):
        inputs[package.name] = package
    if sum(name.endswith('.tar.gz') for name in inputs) not in (2, 3):
        raise RuntimeError('expected two default archives and an optional photo archive')
    for name, path in inputs.items():
        destination = f'{stage}/{name}'
        adb(transport, 'push', str(path), destination)
        readback = shell(transport, 'sha256sum', destination).split()[0]
        if readback != hashlib.sha256(path.read_bytes()).hexdigest():
            raise RuntimeError(f'upload checksum differs: {name}')
    return {'stage': stage, 'transport': transport, 'files_verified': len(inputs)}


def operation(stage, action):
    if not STAGE.fullmatch(stage or ''):
        raise ValueError('specify the exact acceptance stage')
    request = secrets.token_hex(6)
    transport = target()
    if shell(transport, 'id', '-u') != '0':
        raise RuntimeError('expected existing Root ADB')
    shell(transport, 'systemd-run', '--no-block', '--collect',
          f'--unit=a5-foundation-{request}', '--property=RuntimeMaxSec=120s',
          '/usr/bin/python3', '-B', f'{stage}/camera_lifecycle.py', action, request)
    receipt = f'{stage}/receipt-{request}.json'
    print(f'Waiting for {action} receipt {receipt}', file=sys.stderr, flush=True)
    deadline = time.monotonic() + 130
    while time.monotonic() < deadline:
        try:
            live = target()
            data = json.loads(shell(live, 'cat', receipt))
        except (RuntimeError, subprocess.TimeoutExpired, ValueError):
            time.sleep(1.25)
            continue
        print(json.dumps(data, ensure_ascii=False, sort_keys=True), flush=True)
        return 0 if data['ok'] else 1
    raise RuntimeError(f'No receipt yet. Recheck {receipt} before retrying.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('stage', 'park', 'install', 'install-photo', 'status', 'uninstall-photo', 'uninstall', 'recover', 'restore'))
    parser.add_argument('--stage')
    parser.add_argument('--legacy', type=Path)
    parser.add_argument('--artifacts', type=Path, default=REPO / 'dist')
    args = parser.parse_args()
    if args.action == 'stage':
        if args.legacy is None:
            parser.error('--legacy expects the local Action 5 support source tree')
        print(json.dumps(setup(args.legacy, args.artifacts), sort_keys=True))
    else:
        return operation(args.stage, args.action)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
