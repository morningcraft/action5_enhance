#!/usr/bin/env python3
"""Check or request a normal Linux shutdown from the supported USB-connected camera."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess

from c5_camera_control import (NativeCamera, media_writers, native_processes, operation_lock,
                               require_no_probe_recording, require_usb_root)


RUN = Path('/run/a5-2x')
LIFECYCLE = Path('/data/local/a5-open-lifecycle/current.json')
SYSTEMCTL = '/bin/systemctl'
SHUTDOWN_UNIT = 'a5-c5-shutdown'


def idle_profile():
    require_usb_root()
    require_no_probe_recording()
    if any((RUN / item).exists() for item in ('maintenance', 'pending.job')):
        raise RuntimeError('Camera maintenance is active')
    if LIFECYCLE.exists():
        with LIFECYCLE.open('rb') as source:
            raw = source.read(8193)
        if len(raw) > 8192:
            raise RuntimeError('Unexpected camera installation state')
        record = json.loads(raw)
        if not isinstance(record, dict) or record.get('pending') is not None:
            raise RuntimeError('Camera installation has a pending transaction')
    before = native_processes()
    camera = NativeCamera()
    profile = camera.mode_profile()
    if profile == 1 and camera.record_state() != 3:
        raise RuntimeError('Recording is active or saving')
    if profile == 5 and camera.capture_state() != 0:
        raise RuntimeError('A photo capture is active')
    if profile not in (1, 5):
        raise RuntimeError('Use idle ordinary photo or video mode to shut down')
    if before != native_processes() or media_writers(before):
        raise RuntimeError('Camera is saving media or its service generation changed')
    return profile


def shutdown(check=False, commit=False):
    require_usb_root()
    with operation_lock():
        mode = idle_profile()
        if check:
            return {'status': 'idle', 'mode_profile': mode, 'route': 'linux-systemd'}
        if commit:
            subprocess.run([SYSTEMCTL, '--no-block', 'poweroff'], check=True, timeout=4)
            return {'status': 'request_accepted', 'mode_profile': mode, 'route': 'linux-systemd'}
        subprocess.run(['/usr/bin/systemd-run', '--quiet', '--collect', '--unit=' + SHUTDOWN_UNIT,
                        '--on-active=2s', '--timer-property=AccuracySec=100ms',
                        '--property=RuntimeMaxSec=10s',
                        '/usr/bin/python3', '-B', str(Path(__file__).resolve()), '--commit'],
                       check=True, timeout=4)
        return {'status': 'scheduled', 'mode_profile': mode, 'route': 'linux-systemd'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--check', action='store_true')
    options.add_argument('--commit', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    signal.alarm(9)
    try:
        print(json.dumps(shutdown(args.check, args.commit)), flush=True)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({'status': 'error', 'error': str(error)}), flush=True)
        return 1
    finally:
        signal.alarm(0)
    return 0


if __name__ == '__main__':
    os._exit(main())
