#!/usr/bin/env python3
"""Collect one USB-attached scene from the two GUI event threads."""

import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import struct
import sys
import time


RUN = Path('/run/a5-2x')
USB_STATE = Path('/sys/class/udc/a600000.dwc3/state')
REQUEST = 'ui-scene.request'
NOTIFY = 'ui-scene.notify'
NOTIFY_LAYOUT = struct.Struct('<IIQ')
REQUEST_TAG = 'A5_UI_SCENE1'
REQUEST_NS = 3_000_000_000
SCREEN_LIMIT = 64 * 1024
RESULT_SCHEMA = 'a5-ui-scene/v1'
SCREEN_SCHEMA = 'a5-ui-scene-screen/v1'
TEMP_NAME = re.compile(r'(?:ui-scene-[0-9a-f]{32}-[01]\.json(?:\.tmp)?|\.ui-scene-[0-9a-f]{32}\.tmp)')
LOCK_EX = 2
LOCK_NB = 4
LIBC = ctypes.CDLL(None, use_errno=True)
LIBC.flock.argtypes = (ctypes.c_int, ctypes.c_int)
LIBC.flock.restype = ctypes.c_int


def lock(fd, operation):
    # The camera's Python build omits fcntl. Its C library provides flock.
    if LIBC.flock(fd, operation) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


class Stopped(Exception):
    pass


def stop(_signal, _frame):
    raise Stopped


def usb_connected():
    try:
        return USB_STATE.read_text(encoding='ascii').strip() == 'configured'
    except (OSError, UnicodeError):
        return False


def report(status, started_ns, screens=()):
    return {'schema': RESULT_SCHEMA, 'status': status,
            'elapsed_ms': (time.monotonic_ns() - started_ns) // 1_000_000,
            'screens': list(screens)}


def unlink_temporary_files(directory_fd):
    for name in os.listdir(directory_fd):
        if TEMP_NAME.fullmatch(name):
            os.unlink(name, dir_fd=directory_fd)


def withdraw_request(directory_fd, request_fd):
    # Native producers hold a shared lock only while revalidating and publishing.
    # Once withdrawn, a producer that had opened the inode can no longer publish.
    stale_fd = None
    if request_fd is None:
        try:
            stale_fd = os.open(REQUEST, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
    try:
        active_fd = request_fd if request_fd is not None else stale_fd
        if active_fd is not None:
            lock(active_fd, LOCK_EX)
        try:
            os.unlink(REQUEST, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        unlink_temporary_files(directory_fd)
    finally:
        if stale_fd is not None:
            os.close(stale_fd)


def read_screen(directory_fd, token, display, started_ns, deadline):
    name = f'ui-scene-{token}-{display}.json'
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        with os.fdopen(fd, 'rb') as source:
            metadata = os.fstat(source.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077 or
                    metadata.st_size > SCREEN_LIMIT):
                return None
            raw = source.read(SCREEN_LIMIT + 1)
        if len(raw) > SCREEN_LIMIT:
            return None
        value = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(value, dict) or value.get('schema') != SCREEN_SCHEMA or value.get('token') != token:
        return None
    if type(value.get('display')) is not int or value['display'] != display:
        return None
    captured_ns = value.get('monotonic_ns')
    if type(captured_ns) is not int or not started_ns <= captured_ns <= min(deadline, time.monotonic_ns()):
        return None
    return scene_fields(value)


def scene_fields(value):
    state = value.get('state')
    pid = number(value.get('pid'), 1, (1 << 31) - 1)
    start_ticks = number(value.get('start_ticks'), 1, (1 << 63) - 1)
    if state not in ('observed', 'power_gated') or pid is None or start_ticks is None:
        return None
    result = {key: value[key] for key in ('schema', 'display', 'monotonic_ns', 'state')}
    result.update(pid=pid, start_ticks=start_ticks)
    if state == 'power_gated':
        return result
    layout, menu, font, rows = (value.get(key) for key in ('layout', 'native_menu', 'font_summary', 'lut_rows'))
    if not all(isinstance(item, dict) for item in (layout, menu, font)) or not isinstance(rows, list):
        return None
    page = menu.get('current_page')
    result['layout'] = {
        **{key: rectangle(layout.get(key)) for key in ('source', 'derived', 'liveview_canvas_bounds')},
        'rotation': number(layout.get('rotation')),
        'device_orientation': number(layout.get('device_orientation')),
        'device_size': dimensions(layout.get('device_size'), 2),
        'photo_aspect': number(layout.get('photo_aspect'), 0, 3),
        'photo_zoom': number(layout.get('photo_zoom'), 1, 2),
        'last_extension_refresh_monotonic_ns': number(layout.get('last_extension_refresh_monotonic_ns'),
                                                       1, value['monotonic_ns']),
    }
    result['native_menu'] = {
        'current_page': page if page in ('unknown', 'native_menu', 'lut', 'parameter_menu', 'liveview') else 'unknown',
        **{key: number(menu.get(key)) for key in ('menu_count', 'dialog_count')},
        **{key: flag(menu.get(key)) for key in ('usb_dialog', 'liveview_attached')},
    }
    result['grid'] = grid_fields(value.get('grid'))
    result['font_summary'] = {
        **{key: number(font.get(key)) for key in ('visible_rows', 'cached_entries_read', 'versions',
                                                'requested_missing', 'override_calls')},
        **{key: flag(font.get(key)) for key in ('lut_current', 'row_scan_limited', 'glyph_scan_incomplete',
                                              'initialized', 'disabled', 'active')},
    }
    result['lut_rows'] = [{'column': row['column'], 'bounds': rectangle(row.get('bounds')),
                           'primary': text_fields(row.get('primary')), 'shadow': text_fields(row.get('shadow'))}
                          for row in rows[:16] if isinstance(row, dict) and row.get('column') in ('name', 'strength')]
    return result


def number(value, low=0, high=(1 << 32) - 1):
    return value if type(value) is int and low <= value <= high else None


def flag(value):
    return value if type(value) is bool else None


def dimensions(value, size, low=0, high=(1 << 32) - 1):
    if isinstance(value, list) and len(value) == size and all(number(n, low, high) is not None for n in value):
        return value
    return None


def rectangle(value):
    return dimensions(value, 4, -(1 << 31), (1 << 31) - 1)


def grid_fields(value):
    if not isinstance(value, dict):
        return None
    result = {key: rectangle(value.get(key)) for key in ('native_rect', 'bounds', 'portrait_parent_bounds')}
    result['visible'] = flag(value.get('visible'))
    for key in ('landscape_image', 'portrait_image'):
        image = value.get(key)
        result[key] = {'bounds': rectangle(image.get('bounds')), 'visible': flag(image.get('visible'))} if isinstance(
            image, dict) else None
    return result


def text_fields(value):
    if not isinstance(value, dict):
        return None
    text = value.get('text')
    redacted = value.get('text_redacted') is True or (
        text is not None and (not isinstance(text, str) or len(text) > 64 or
                              bool(text and not text.isprintable()) or '/' in text or '\\' in text))
    zero_area = value.get('cached_zero_area_codepoints')
    return {
        **{key: number(value.get(key)) for key in ('font_size', 'cached_ink_codepoints', 'unobserved_codepoints')},
        **{key: flag(value.get(key)) for key in ('font_bound', 'font_matches_expected', 'text_complete',
                                               'processed_complete', 'content_matches_processed')},
        'text': None if redacted else text,
        'text_redacted': redacted,
        'cached_zero_area_codepoints': [cp for cp in zero_area[:64] if number(cp, 0, 0x10ffff) is not None]
        if not redacted and isinstance(zero_area, list) else [],
    }


def capture():
    started_ns = time.monotonic_ns()
    if not usb_connected():
        return report('disconnected', started_ns)
    directory_fd = os.open(RUN, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        metadata = os.fstat(directory_fd)
        if metadata.st_uid != 0 or metadata.st_mode & 0o022:
            raise OSError('Unsafe GUI runtime directory')
        # A lock on the existing directory has no persistent lock file.
        lock(directory_fd, LOCK_EX | LOCK_NB)
        withdraw_request(directory_fd, None)
        return capture_locked(directory_fd)
    finally:
        os.close(directory_fd)


def capture_locked(directory_fd):
    started_ns = time.monotonic_ns()
    deadline = started_ns + REQUEST_NS
    token = secrets.token_hex(16)
    temporary = f'.ui-scene-{token}.tmp'
    if not usb_connected():
        return report('disconnected', started_ns)
    notify_fd = os.open(NOTIFY, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    request_fd = None
    screens = {}
    try:
        metadata = os.fstat(notify_fd)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid() or
                stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_size != NOTIFY_LAYOUT.size):
            raise OSError('Unsafe GUI scene notification mapping')
        request_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                             dir_fd=directory_fd)
        request = f'{REQUEST_TAG} {token} {deadline}\n'.encode('ascii')
        if os.write(request_fd, request) != len(request):
            raise OSError('Incomplete GUI scene request')
        os.rename(temporary, REQUEST, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        # Publish the deadline before waking either GUI. The request itself
        # remains the token/lease authority for all reads and writes.
        if os.pwrite(notify_fd, struct.pack('<Q', deadline), 8) != 8 or (
                os.pwrite(notify_fd, struct.pack('<II', 1, 1), 0) != 8):
            raise OSError('Incomplete GUI scene notification')
        while usb_connected():
            for display in (0, 1):
                if display not in screens:
                    screen = read_screen(directory_fd, token, display, started_ns, deadline)
                    if screen is not None:
                        screens[display] = screen
            remaining_ns = deadline - time.monotonic_ns()
            if len(screens) == 2 or remaining_ns <= 0:
                break
            time.sleep(min(0.04, remaining_ns / 1_000_000_000))
        if not usb_connected():
            return report('disconnected', started_ns)
        values = [screens[display] for display in sorted(screens)]
        status = 'complete' if len(values) == 2 and all(s['state'] == 'observed' for s in values) else (
            'partial' if values else 'timeout')
        return report(status, started_ns, values)
    finally:
        try:
            try:
                if request_fd is not None:
                    os.pwrite(notify_fd, NOTIFY_LAYOUT.pack(0, 0, 0), 0)
            finally:
                withdraw_request(directory_fd, request_fd)
        finally:
            if request_fd is not None:
                os.close(request_fd)
            os.close(notify_fd)


def main():
    if sys.argv[1:] == ['--collect']:
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGHUP, stop)
        try:
            receipt = capture()
        except Stopped:
            return 1
        except OSError:
            print('GUI scene is unavailable or another request is active.', file=sys.stderr)
            return 1
        print(json.dumps(receipt, separators=(',', ':')))
        return 0
    if sys.argv[1:]:
        return 2
    # A transient job retains cleanup responsibility even when ADB drops the
    # client. The USB gadget state also ends an in-flight request early.
    executable = '/usr/bin/python3'
    os.execvp('systemd-run', ['systemd-run', '--quiet', '--pipe', '--wait', '--collect',
                             '--unit=a5-ui-scene', '--property=RuntimeMaxSec=6s',
                             '--property=TimeoutStopSec=1s', executable, '-B', os.path.abspath(__file__), '--collect'])


if __name__ == '__main__':
    sys.exit(main())
