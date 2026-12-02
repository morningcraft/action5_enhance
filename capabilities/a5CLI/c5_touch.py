#!/usr/bin/env python3
"""Inject one bounded touch gesture into an awake Action 5 Pro panel."""

import argparse
import ctypes
import errno
import json
import os
from pathlib import Path
import signal
import stat
import struct
import sys
import time


# Panel names and axis maxima are stable on the supported device. Event indexes
# changed between boots. DPMS connectors were matched by their native modes.
PANELS = {
    'rear': ('fts_ts_3269', 'card0-DSI-1', 400, 712),
    'front': ('fts_ts', 'card0-DSI-2', 342, 342),
}
USB_STATE = Path('/sys/class/udc/a600000.dwc3/state')
DRM = Path('/sys/class/drm')
INPUT = Path('/sys/class/input')
INPUT_DEVICE = Path('/dev/input')
INPUT_EVENT = struct.Struct('@llHHi')
ABSINFO = struct.Struct('@6i')
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_MT_SLOT = 0x2f
ABS_MT_TOUCH_MAJOR = 0x30
ABS_MT_POSITION_X, ABS_MT_POSITION_Y = 0x35, 0x36
ABS_MT_TRACKING_ID = 0x39
ABS_MT_PRESSURE = 0x3a
BTN_TOOL_FINGER, BTN_TOUCH = 0x145, 0x14a
SYNC = (EV_SYN, 0, 0)
RELEASE = ((EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, -1),
           (EV_KEY, BTN_TOOL_FINGER, 0), (EV_KEY, BTN_TOUCH, 0), SYNC)
CHECK_INTERVAL = 0.025
DEADLINE_GRACE = 0.150
LOCK_EX_NONBLOCK = 2 | 4
POLL_LOST = 0x08 | 0x10 | 0x20  # POLLERR | POLLHUP | POLLNVAL
LIBC = ctypes.CDLL(None, use_errno=True)
LIBC.ioctl.argtypes = (ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p)
LIBC.ioctl.restype = ctypes.c_int
LIBC.flock.argtypes = (ctypes.c_int, ctypes.c_int)
LIBC.flock.restype = ctypes.c_int
LIBC.poll.argtypes = (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int)
LIBC.poll.restype = ctypes.c_int


class TouchError(Exception):
    pass


class PollFD(ctypes.Structure):
    _fields_ = [('fd', ctypes.c_int), ('events', ctypes.c_short), ('revents', ctypes.c_short)]


def now():
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


def read_value(path):
    try:
        return path.read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        return None


def read_input(fd, code, buffer):
    # Linux _IOR('E', code, size), with the native AArch64 ioctl size layout.
    request = 0x80004500 | ctypes.sizeof(buffer) << 16 | code
    if LIBC.ioctl(fd, request, buffer) < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def axis_range(fd, axis):
    data = ctypes.create_string_buffer(ABSINFO.size)
    read_input(fd, 0x40 + axis, data)
    return ABSINFO.unpack(data.raw)[1:3]


def select_panel(name):
    nodes = []
    for event in INPUT.glob('event*/device/name'):
        node = event.parent.parent.name
        if node[5:].isdigit() and read_value(event) == name:
            nodes.append(INPUT_DEVICE / node)
    if len(nodes) != 1:
        raise TouchError(f'expected exactly one input device named {name}')
    return nodes[0]


def verify_panel(fd, name, width, height):
    if not stat.S_ISCHR(os.fstat(fd).st_mode):
        raise TouchError('the panel input path is not a character device')
    actual_name = ctypes.create_string_buffer(128)
    read_input(fd, 0x06, actual_name)  # EVIOCGNAME
    if actual_name.value != name.encode('ascii'):
        raise TouchError('the panel input identity changed')
    if (axis_range(fd, ABS_MT_POSITION_X), axis_range(fd, ABS_MT_POSITION_Y)) != ((0, width), (0, height)):
        raise TouchError('the panel input axes did not match the supported device')
    if LIBC.flock(fd, LOCK_EX_NONBLOCK) != 0:
        error = ctypes.get_errno()
        if error in (errno.EAGAIN, errno.EACCES):
            raise TouchError('another touch gesture is in progress')
        raise OSError(error, os.strerror(error))


def require_idle_panel(fd):
    first_slot, last_slot = axis_range(fd, ABS_MT_SLOT)
    if first_slot != 0 or not 0 <= last_slot < 32:
        raise TouchError('the panel slot range did not match the supported device')
    tracking = (ctypes.c_int * (last_slot + 2))(ABS_MT_TRACKING_ID)
    read_input(fd, 0x0a, tracking)  # EVIOCGMTSLOTS
    if any(value != -1 for value in tracking[1:]):
        raise TouchError('the panel already has an active touch')


def contact_shape(fd):
    shape = []
    for axis in (ABS_MT_TOUCH_MAJOR, ABS_MT_PRESSURE):
        try:
            minimum, maximum = axis_range(fd, axis)
        except OSError as error:
            if error.errno != errno.EINVAL:
                raise
            continue
        if maximum > 0:
            shape.append((EV_ABS, axis, max(minimum, min(10, maximum))))
    return shape


def send_frame(fd, events):
    data = b''.join(INPUT_EVENT.pack(0, 0, *event) for event in events)
    while data:
        written = os.write(fd, data)
        if written <= 0 or written % INPUT_EVENT.size:
            raise TouchError('incomplete panel input write')
        data = data[written:]


def release_contact(fd):
    # A short write or transient I/O error must still get a full release attempt.
    try:
        send_frame(fd, RELEASE)
    except (OSError, TouchError):
        send_frame(fd, RELEASE)


class Connection:
    def __init__(self, connector):
        self.connector = DRM / connector
        self.streams = (PollFD * 2)(PollFD(1, 0, 0), PollFD(2, 0, 0))
        self.stopped = False

    def stop(self, _signal, _frame):
        # Mark cancellation without throwing into the release sequence.
        self.stopped = True

    def check(self):
        transport = LIBC.poll(self.streams, len(self.streams), 0)
        if self.stopped or any(stream.revents & POLL_LOST for stream in self.streams):
            raise TouchError('the command connection closed')
        if transport < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        if read_value(USB_STATE) != 'configured':
            raise TouchError('an active direct USB connection is required')
        if (read_value(self.connector / 'dpms') != 'On' or
                read_value(self.connector / 'status') != 'connected'):
            raise TouchError('the selected display is asleep or unavailable')

    def wait_until(self, target, deadline):
        while True:
            self.check()
            current = now()
            if current >= deadline:
                raise TouchError('the touch gesture timed out')
            if current >= target:
                return
            time.sleep(min(CHECK_INTERVAL, target - current))


def perform(fd, gesture, connection):
    x, y, end_x, end_y, duration = gesture
    shape = contact_shape(fd)
    down = [(EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, 1),
            (EV_ABS, ABS_MT_POSITION_X, x), (EV_ABS, ABS_MT_POSITION_Y, y),
            *shape, (EV_KEY, BTN_TOOL_FINGER, 1), (EV_KEY, BTN_TOUCH, 1), SYNC]
    require_idle_panel(fd)
    connection.check()
    began = now()
    finish = began + duration / 1000
    deadline = finish + DEADLINE_GRACE
    try:
        send_frame(fd, down)
        if end_x is None:
            connection.wait_until(finish, deadline)
        else:
            steps = max(5, min(24, round(duration / 35)))
            for step in range(1, steps + 1):
                connection.wait_until(began + (finish - began) * step / steps, deadline)
                send_frame(fd, ((EV_ABS, ABS_MT_POSITION_X, x + (end_x - x) * step // steps),
                                (EV_ABS, ABS_MT_POSITION_Y, y + (end_y - y) * step // steps), SYNC))
    finally:
        release_contact(fd)


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog='Use raw digitizer coordinates. Rear x=0–399 y=0–711. Front x/y=0–341.')
    parser.add_argument('panel', choices=PANELS)
    gestures = parser.add_subparsers(dest='gesture', required=True)
    for name in ('tap', 'long-press', 'swipe'):
        action = gestures.add_parser(name)
        action.add_argument('x', type=int)
        action.add_argument('y', type=int)
        if name == 'swipe':
            action.add_argument('end_x', type=int)
            action.add_argument('end_y', type=int)
        if name == 'long-press':
            action.add_argument('ms', type=int, nargs='?', default=800, help='500–2000 ms, default 800')
        if name == 'swipe':
            action.add_argument('ms', type=int, nargs='?', default=280, help='150–1200 ms, default 280')
    args = parser.parse_args(argv)
    _, _, width, height = PANELS[args.panel]
    points = [(args.x, args.y)]
    if args.gesture == 'swipe':
        points.append((args.end_x, args.end_y))
        if points[0] == points[1]:
            parser.error('swipe start and end must differ')
    if any(not (0 <= x < width and 0 <= y < height) for x, y in points):
        parser.error(f'{args.panel} coordinates must be in x=0–{width - 1}, y=0–{height - 1}')
    if args.gesture in ('long-press', 'swipe'):
        minimum, maximum = (500, 2000) if args.gesture == 'long-press' else (150, 1200)
        if not minimum <= args.ms <= maximum:
            parser.error(f'{args.gesture} duration must be between {minimum} and {maximum} ms')
    return args


def main(argv=None):
    args = parse_args(argv)
    if sys.platform != 'linux' or os.uname().machine != 'aarch64' or INPUT_EVENT.size != 24:
        raise TouchError('the touch helper must run on the camera')
    name, connector, width, height = PANELS[args.panel]
    connection = Connection(connector)
    for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, connection.stop)
    connection.check()
    node = select_panel(name)
    duration = getattr(args, 'ms', 120)
    gesture = args.x, args.y, getattr(args, 'end_x', None), getattr(args, 'end_y', None), duration
    fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        verify_panel(fd, name, width, height)
        perform(fd, gesture, connection)
    finally:
        os.close(fd)
    print(json.dumps({'status': 'injected', 'panel': args.panel, 'gesture': args.gesture, 'duration_ms': duration}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, TouchError) as error:
        print(f'c5 touch: {error}', file=sys.stderr)
        raise SystemExit(1)
