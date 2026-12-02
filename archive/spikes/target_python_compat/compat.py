"""Isolated ctypes feasibility spike; deliberately NOT a stdlib replacement.

64-bit Linux aarch64/x86_64 and Darwin arm64/x86_64 ABI only. No imports of
fcntl/mmap/resource, no sys.modules injection, no activation or device code.
"""
import ctypes as C
import errno
import os
import platform
import stat
import sys
import threading
from contextlib import contextmanager

_MACHINE = platform.machine().lower()
if C.sizeof(C.c_void_p) != 8 or C.sizeof(C.c_long) != 8 or _MACHINE not in ('arm64', 'aarch64', 'x86_64', 'amd64'):
    raise RuntimeError('unsupported 64-bit ABI; no guessed fallback')
if sys.platform not in ('linux', 'darwin'):
    raise RuntimeError('unsupported libc ABI')
LIBC = C.CDLL(None, use_errno=True)
LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8
PROT_READ, PROT_WRITE, MAP_SHARED = 1, 2, 1
ACCESS_READ, ACCESS_WRITE = 1, 2
MAX_MAP = 64 * 1024 * 1024
RLIMIT_CORE, RLIMIT_FSIZE = 4, 1
RLIMIT_NOFILE, RLIMIT_AS = (7, 9) if sys.platform == 'linux' else (8, 5)
RLIM_INFINITY = (1 << 64) - 1 if sys.platform == 'linux' else (1 << 63) - 1

LIBC.flock.argtypes = [C.c_int, C.c_int]
LIBC.flock.restype = C.c_int
LIBC.mmap.argtypes = [C.c_void_p, C.c_size_t, C.c_int, C.c_int, C.c_int, C.c_int64]
LIBC.mmap.restype = C.c_void_p
LIBC.munmap.argtypes = [C.c_void_p, C.c_size_t]
LIBC.munmap.restype = C.c_int


class Rlimit(C.Structure):
    _fields_ = [('current', C.c_uint64), ('maximum', C.c_uint64)]


LIBC.getrlimit.argtypes = [C.c_int, C.POINTER(Rlimit)]
LIBC.getrlimit.restype = C.c_int
LIBC.setrlimit.argtypes = [C.c_int, C.POINTER(Rlimit)]
LIBC.setrlimit.restype = C.c_int


def _integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid ' + label)
    return value


def _check(result):
    if result == -1:
        error = C.get_errno()
        raise OSError(error, os.strerror(error))


def flock(fd, operation):
    _integer(fd, 0, (1 << 31) - 1, 'fd')
    if type(operation) is not int or operation not in (LOCK_SH, LOCK_EX, LOCK_UN, LOCK_SH | LOCK_NB, LOCK_EX | LOCK_NB):
        raise ValueError('unsupported flock operation')
    while True:
        result = LIBC.flock(fd, operation)
        error = C.get_errno()
        if result == 0:
            return
        if error == errno.EINTR:
            continue
        raise OSError(error, os.strerror(error))  # EAGAIN maps to BlockingIOError.


def getrlimit(resource):
    if type(resource) is not int or resource not in (RLIMIT_CORE, RLIMIT_FSIZE, RLIMIT_NOFILE, RLIMIT_AS):
        raise ValueError('unsupported resource')
    out = Rlimit()
    _check(LIBC.getrlimit(resource, C.byref(out)))
    return out.current, out.maximum


def setrlimit(resource, limits):
    # This API changes the caller; verification invokes it ONLY in disposable children.
    getrlimit(resource)
    if not isinstance(limits, tuple) or len(limits) != 2:
        raise ValueError('limit pair required')
    soft, hard = (_integer(x, 0, RLIM_INFINITY, 'limit') for x in limits)
    if soft > hard:
        raise ValueError('soft limit exceeds hard limit')
    _check(LIBC.setrlimit(resource, C.byref(Rlimit(soft, hard))))


class SharedMap:
    """MAP_SHARED fixed region; only slicing and scoped raw-pointer loans.

    Not a Python buffer exporter. Kept distinct from mmap.mmap so unsupported
    operations cannot quietly pretend to be compatible on Python 3.10.
    """
    def __init__(self, fd, length, access=ACCESS_WRITE, offset=0):
        _integer(fd, 0, (1 << 31) - 1, 'fd')
        _integer(length, 1, MAX_MAP, 'length')
        _integer(offset, 0, (1 << 63) - 1, 'offset')
        if type(access) is not int or access not in (ACCESS_READ, ACCESS_WRITE):
            raise ValueError('unsupported access')
        if offset % os.sysconf('SC_PAGE_SIZE'):
            raise ValueError('offset must be page aligned')
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size < offset + length:
            raise ValueError('mapping exceeds regular backing file')
        protection = PROT_READ | (PROT_WRITE if access == ACCESS_WRITE else 0)
        address = LIBC.mmap(None, length, protection, MAP_SHARED, fd, offset)
        if address == C.c_void_p(-1).value:
            _check(-1)
        if address is None:
            # A valid zero address cannot be represented safely by ctypes pointers.
            _check(LIBC.munmap(address, length))
            raise RuntimeError('zero-address mapping refused')
        self._address, self.length, self.access = address, length, access
        self.closed, self._loans = False, 0
        self._lock=threading.RLock()

    def _range(self, key):
        if self.closed:
            raise ValueError('mapping closed')
        if isinstance(key, slice):
            start, stop, step = key.indices(self.length)
            if step != 1:
                raise ValueError('strided access is outside spike scope')
            return start, max(start, stop), False
        if type(key) is not int:
            raise TypeError('integer or slice required')
        index = key + self.length if key < 0 else key
        if not 0 <= index < self.length:
            raise IndexError('mapping index')
        return index, index + 1, True

    def __getitem__(self,key):
        with self._lock:return self._read(key)

    def _read(self, key):
        start, stop, integer = self._range(key)
        data = C.string_at(self._address + start, stop - start)
        return data[0] if integer else data

    def __setitem__(self,key,value):
        with self._lock:self._write(key,value)

    def _write(self, key, value):
        start, stop, integer = self._range(key)
        if self.access != ACCESS_WRITE:
            raise TypeError('read-only mapping')
        if integer:
            value = bytes([_integer(value, 0, 255, 'byte')])
        if not isinstance(value, (bytes, bytearray)) or len(value) != stop - start:
            raise ValueError('fixed-size bytes assignment required')
        C.memmove(self._address + start, bytes(value), len(value))

    @contextmanager
    def borrow(self, writable=False):
        with self._lock:
            if self.closed or (writable and self.access != ACCESS_WRITE):
                raise ValueError('invalid pointer loan')
            self._loans += 1
        try:
            yield self._address
        finally:
            with self._lock:self._loans -= 1

    def close(self):
        with self._lock:self._close()

    def _close(self):
        if self.closed:
            return
        if self._loans:
            raise BufferError('active pointer loan')
        _check(LIBC.munmap(self._address, self.length))
        self.closed = True
        self._address = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
