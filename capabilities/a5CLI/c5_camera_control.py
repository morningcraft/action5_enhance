#!/usr/bin/env python3
"""One ordinary video recording action over a direct USB connection."""

import argparse
from contextlib import contextmanager
import ctypes as C
import errno
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import time


USB_STATE = Path('/sys/class/udc/a600000.dwc3/state')
LOCK = Path('/run/a5-2x/c5-camera-control.lock')
PROBE_OWNER = Path('/run/a5-video-lut/owned-recording')
PROC_ROOT = Path('/proc')
MEDIA_ROOTS = tuple(Path('/mnt/media_rw') / name for name in ('emulated', 'sd'))
SERVICES = ('dji_camera3', 'qmmf-server')

# Public SDK values verified by the ordinary recording probe and native logs.
VIDEO_PROFILE, PHOTO_PROFILE = 1, 5
RECORDING, RECORD_IDLE = 1, 3
CAPTURE_IDLE = 0
WRITER_SUFFIXES = {'.mp4', '.lrf', '.trinf'}
RECORD_TIMEOUT = 10
STOP_TIMEOUT = 12
COMMAND_TIMEOUT = 16


class ControlError(RuntimeError):
    pass


def bound_runtime(seconds):
    # The default Linux action interrupts even a stuck native Binder call.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(seconds)


def require_usb_root():
    if os.geteuid() != 0:
        raise ControlError('root required')
    try:
        usb = USB_STATE.read_text(encoding='ascii').strip()
    except OSError as error:
        raise ControlError('direct USB state unavailable') from error
    if usb != 'configured':
        raise ControlError('an active direct USB connection is required')


@contextmanager
def operation_lock():
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ControlError('camera operation lock is unavailable')
        # The camera Python build lacks fcntl. Use its libc flock, like C5 touch.
        libc = C.CDLL(None, use_errno=True)
        libc.flock.argtypes = (C.c_int, C.c_int)
        libc.flock.restype = C.c_int
        if libc.flock(fd, 2 | 4) != 0:  # LOCK_EX | LOCK_NB
            error = C.get_errno()
            if error in (errno.EAGAIN, errno.EACCES):
                raise ControlError('another C5 camera operation is in progress')
            raise OSError(error, os.strerror(error))
        yield
    finally:
        os.close(fd)


def require_no_probe_recording():
    try:
        PROBE_OWNER.lstat()
    except FileNotFoundError:
        return
    raise ControlError('an independent recording probe owns the camera')


def native_processes():
    result = subprocess.run(['pidof', *SERVICES], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, timeout=2)
    values = result.stdout.split()
    if result.returncode or len(values) != len(SERVICES) or not all(pid.isdigit() for pid in values):
        raise ControlError('native camera services are unavailable')
    pids = tuple(sorted(set(values)))
    if len(pids) != len(SERVICES):
        raise ControlError('native camera service identity is ambiguous')
    return pids


def media_writers(processes):
    """Find writable media descriptors, leaving media libraries untouched."""
    found = set()
    for pid in processes:
        proc = PROC_ROOT / pid
        for entry in (proc / 'fd').iterdir():
            try:
                target = os.readlink(entry)
                path = Path(target.removesuffix(' (deleted)'))
                if path.suffix.lower() not in WRITER_SUFFIXES:
                    continue
                fields = (proc / 'fdinfo' / entry.name).read_text(encoding='ascii').splitlines()
                flags = next((int(line.split()[1], 8) for line in fields if line.startswith('flags:')), None)
            except FileNotFoundError:
                # Native descriptors can close while /proc is being sampled.
                continue
            if flags is None:
                raise ControlError('native media writer flags unavailable')
            if (flags & os.O_ACCMODE) in (os.O_WRONLY, os.O_RDWR):
                found.add(target)
    return sorted(found)


def require_writable_storage():
    with (PROC_ROOT / 'mounts').open(encoding='ascii') as mounts:
        for line in mounts:
            _, location, _, options, *_ = line.split()
            root = Path(location)
            if root not in MEDIA_ROOTS or 'rw' not in options.split(','):
                continue
            dcim = root / 'DCIM'
            if dcim.is_dir() and os.access(dcim, os.W_OK | os.X_OK) and os.statvfs(dcim).f_bavail > 0:
                return
    raise ControlError('no writable native recording storage with free space')


def main_media(writers):
    return [name for name in writers if Path(name).suffix.lower() == '.mp4'
            and any(root / 'DCIM' in Path(name).parents for root in MEDIA_ROOTS)]


def media_receipts(paths):
    files = []
    for name in paths:
        try:
            file_stat = Path(name).stat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(file_stat.st_mode) and file_stat.st_size > 4096:
            files.append({'path': name, 'bytes': file_stat.st_size})
    return files


class NativeCamera:
    def __init__(self):
        self.lib = C.CDLL('libdcam_camera_service_client.so')
        device = C.c_void_p
        output = C.POINTER(C.c_int)
        for name, arguments in (
                ('camera_manager_create', [device, device]),
                ('camera_manager_connect_camera', [device, C.c_int, C.POINTER(device)]),
                ('camera_get_mode_profile', [device, output]),
                ('camera_get_record_state', [device, output]),
                ('camera_get_capture_state', [device, output]),
                ('camera_get_video_format', [device, device]),
                ('camera_start_recording', [device]),
                ('camera_stop_recording', [device])):
            function = getattr(self.lib, name)
            function.argtypes = arguments
            function.restype = C.c_int

        # The SDK retains these pointers for this process's lifetime.
        self.callback = C.CFUNCTYPE(None, device)(lambda unused: None)
        self.context = (C.c_uint64 * 2)(0, C.cast(self.callback, device).value)
        self.listener = C.create_string_buffer(512)
        self.device = device()
        rc = self.lib.camera_manager_create(self.context, self.listener)
        manager = device.from_buffer(self.listener).value
        if rc or not manager or self.lib.camera_manager_connect_camera(manager, 0, C.byref(self.device)):
            raise ControlError('native camera client unavailable')
        if not self.device.value:
            raise ControlError('native camera device unavailable')

    def _get_int(self, function):
        value = C.c_int(-1)
        rc = function(self.device, C.byref(value))
        if rc:
            raise ControlError(f'{function.__name__} failed ({rc})')
        return value.value

    def mode_profile(self):
        return self._get_int(self.lib.camera_get_mode_profile)

    def record_state(self):
        return self._get_int(self.lib.camera_get_record_state)

    def capture_state(self):
        return self._get_int(self.lib.camera_get_capture_state)

    def video_format(self):
        value = C.create_string_buffer(128)
        rc = self.lib.camera_get_video_format(self.device, value)
        if rc:
            raise ControlError(f'native video format unavailable ({rc})')
        return value.raw[:5]

    def start(self):
        return self.lib.camera_start_recording(self.device)

    def stop(self):
        return self.lib.camera_stop_recording(self.device)


def require_same_services(processes):
    if native_processes() != processes:
        raise ControlError('native camera services changed during the operation')


def require_video(camera):
    # The caller selects ordinary video with the camera or the validated
    # mode-selection tool before invoking this command.
    if camera.mode_profile() != VIDEO_PROFILE:
        raise ControlError('select ordinary Video on the camera first')
    camera.video_format()


def wait_for_recording(camera, processes):
    deadline = time.monotonic() + RECORD_TIMEOUT
    while time.monotonic() < deadline:
        require_same_services(processes)
        if camera.record_state() == RECORDING:
            files = media_receipts(main_media(media_writers(processes)))
            if files:
                return files
        time.sleep(.2)
    raise ControlError('native recording and writing MP4 payload could not both be confirmed')


def wait_for_idle(camera, processes):
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        require_same_services(processes)
        if camera.record_state() == RECORD_IDLE and not media_writers(processes):
            return
        time.sleep(.2)
    raise ControlError('native recording did not return idle with all writers closed')


def control_recording(action, camera, processes):
    require_video(camera)
    state = camera.record_state()
    writers = media_writers(processes)
    if action == 'start':
        if state == RECORDING:
            return 'already_recording', wait_for_recording(camera, processes)
        if state != RECORD_IDLE or writers:
            raise ControlError('native recording pipeline is busy')
        require_writable_storage()
    elif state == RECORD_IDLE:
        if writers:
            wait_for_idle(camera, processes)
        return 'already_stopped', []
    elif state != RECORDING or not main_media(writers):
        raise ControlError('an active ordinary MP4 recording could not be confirmed')

    require_usb_root()
    require_no_probe_recording()
    require_same_services(processes)
    require_video(camera)
    if camera.record_state() != state:
        raise ControlError('recording state changed before the request; retry after checking camera status')
    fresh_writers = media_writers(processes)
    if action == 'start':
        if fresh_writers:
            raise ControlError('native recording pipeline is busy')
        rc = camera.start()
        if rc:
            raise ControlError(f'native start rejected ({rc})')
        return 'recording', wait_for_recording(camera, processes)

    paths = main_media(fresh_writers)
    if not paths:
        raise ControlError('the active MP4 writer closed before the request')
    rc = camera.stop()
    if rc:
        raise ControlError(f'native stop rejected ({rc})')
    wait_for_idle(camera, processes)
    files = media_receipts(paths)
    if not files:
        raise ControlError('recording returned idle, but the closed MP4 could not be verified')
    return 'stopped', files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'stop'))
    action = parser.parse_args(argv).action
    bound_runtime(COMMAND_TIMEOUT)
    try:
        require_usb_root()
        with operation_lock():
            require_no_probe_recording()
            processes = native_processes()
            camera = NativeCamera()
            status, files = control_recording(action, camera, processes)
        report = {'ok': True, 'action': action, 'status': status, 'files': files}
    except (ControlError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        report = {'ok': False, 'action': action, 'status': 'error', 'error': str(error)}
    print(json.dumps(report), flush=True)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    # Release the Binder client by process exit, avoiding SDK destructors.
    os._exit(main())
