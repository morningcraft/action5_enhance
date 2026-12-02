#!/usr/bin/env python3
"""Small, bounded GUI diagnostic control over run-file triggers.

These are the same triggers used by the photo-enhance GUI acceptance scripts:
the GUI consumes one marker, performs one action, and removes it.  The helper
restores the diagnostic flags it had to create; it never loops or sleeps on a
frame counter.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

RUN = Path('/run/a5-2x')
GUI = 'dji_gui_on_disp0'
DIAG = RUN / 'diagnostics-enabled'
RENDER = RUN / 'ui-render-offscreen-enabled'
ACTIONS = {'enable': (0, 1), 'right': None, 'left': None,
           'back': None, 'settings-close': None, 'font-proof': None,
           'open': None, 'layout': None}


def gui_pid():
    out = subprocess.check_output(['pidof', GUI], text=True).split()
    if len(out) != 1 or not out[0].isdigit():
        raise RuntimeError('rear GUI is unavailable')
    return int(out[0])


def marker(name, value=''):
    path = RUN / f'{name}-{gui_pid()}'
    if path.exists():
        raise RuntimeError(f'marker already pending: {path.name}')
    path.write_text(value, encoding='utf-8')
    deadline = time.monotonic() + 5
    while path.exists():
        if time.monotonic() > deadline:
            raise RuntimeError(f'GUI did not consume {path.name}')
        time.sleep(.05)


def flags():
    added = []
    for path in (DIAG, RENDER):
        if not path.exists():
            path.touch(mode=0o600)
            added.append(path)
    return added


def restore(added):
    for path in added:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def last_accepted(action):
    try:
        lines = (RUN / 'gui.log').read_text(errors='replace').splitlines()[-200:]
    except OSError:
        return None
    needle = f'UI_ACTION_REQUEST action={action}'
    for line in reversed(lines):
        if needle in line:
            return line.rsplit('accepted=', 1)[-1].strip()
    return None


def do_action(args):
    action = args.action
    if action not in ACTIONS:
        raise RuntimeError(f'unsupported action: {action}')
    value = args.value
    if action in ('enable',):
        if value not in (0, 1):
            raise RuntimeError('enable requires 0 or 1')
    elif action in ('right', 'left'):
        if value is None or value < 0:
            raise RuntimeError(f'{action} requires a non-negative index')
    elif value is not None:
        raise RuntimeError(f'{action} does not take a value')
    added = flags()
    try:
        marker('ui-action', f'{action} {value or 0}')
        accepted = last_accepted(action)
    finally:
        restore(added)
    return {'ok': True, 'action': action, 'value': value, 'accepted': accepted}


def do_open(args):
    added = flags()
    try:
        marker('ui-open-settings')
    finally:
        restore(added)
    return {'ok': True, 'action': 'open-settings'}


def do_render(args):
    label = args.label or f'cli-{int(time.time() * 1000)}'
    if not label.replace('-', '').replace('_', '').isalnum():
        raise RuntimeError('label must be alphanumeric with - or _')
    added = flags()
    try:
        marker('ui-observe', label)
        state = RUN / f'ui-{gui_pid()}-{label}.state.json'
        raw = RUN / f'ui-{gui_pid()}-{label}.raw'
        deadline = time.monotonic() + 8
        while not (state.is_file() and raw.is_file()):
            if time.monotonic() > deadline:
                raise RuntimeError('GUI render did not produce state/raw files')
            time.sleep(.05)
    finally:
        restore(added)
    return {'ok': True, 'label': label, 'state': str(state), 'raw': str(raw),
            'pid': gui_pid()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    action = sub.add_parser('action')
    action.add_argument('action', choices=sorted(ACTIONS))
    action.add_argument('value', nargs='?', type=int)
    action.set_defaults(run=do_action)
    render = sub.add_parser('render')
    render.add_argument('label', nargs='?')
    render.set_defaults(run=do_render)
    op = sub.add_parser('open')
    op.set_defaults(run=do_open)
    args = parser.parse_args(argv)
    result = args.run(args)
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False, separators=(',', ':')))
        raise SystemExit(1)
