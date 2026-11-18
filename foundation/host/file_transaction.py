"""Filesystem transaction for owned extension files. The caller owns service health."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import ctypes
import hashlib
import json
import os
import stat
import tempfile


@dataclass(frozen=True)
class File:
    data: bytes
    mode: int = 0o644

    def pin(self):
        return {'sha256': hashlib.sha256(self.data).hexdigest(), 'mode': self.mode}


def current(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 16 * 1024 * 1024:
            raise ValueError(f'unowned, non-regular or large file: {path.name}')
        data = source.read(16 * 1024 * 1024 + 1)
        if len(data) != info.st_size:
            raise ValueError(f'file size changed: {path.name}')
        return File(data, stat.S_IMODE(info.st_mode))


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def durable_write(path, file):
    fd, temporary = tempfile.mkstemp(prefix='.a5-write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(file.data)
            os.fchmod(output.fileno(), file.mode)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        sync_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def pin(file):
    return file.pin() if file is not None else None


class Transaction:
    """Apply explicit changes, each pinned against an original value and owner.

    Backups and decisions are fsynced before entering the write window. Keep the
    journal until a separately verified service-health decision is committed.
    Reopen the same journal to recover from an interrupted apply.
    """
    def __init__(self, root, journal, allowed):
        self.root = root.resolve(strict=True)
        self.journal = journal.absolute()
        if not self.journal.parent.is_dir() or self.journal.parent.resolve() != self.journal.parent:
            raise ValueError('journal parent must be a real directory')
        self.allowed = frozenset(allowed)
        self.state_file = self.journal / 'state.json'
        self.lock_file = self.journal.parent / '.a5-transaction.lock'

    @contextmanager
    def lock(self):
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        fd = os.open(self.lock_file, flags, 0o600)
        libc = ctypes.CDLL(None, use_errno=True)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError('invalid transaction lock')
            if libc.flock(fd, 2 | 4):
                raise RuntimeError('another extension transaction is active')
            yield
        finally:
            os.close(fd)

    def target(self, name, create=False):
        relative = PurePosixPath(name)
        if (name not in self.allowed or relative.is_absolute() or '..' in relative.parts
                or str(relative) != name):
            raise ValueError(f'outside transaction ownership: {name}')
        folder = self.root
        for part in relative.parts[:-1]:
            parent = folder
            folder = folder / part
            if create and not folder.exists() and not folder.is_symlink():
                folder.mkdir(mode=0o755)
                sync_dir(parent)
            if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                raise ValueError(f'indirect transaction path: {name}')
        return self.root / relative

    def write_state(self, state):
        durable_write(self.state_file, File((json.dumps(state, sort_keys=True) + '\n').encode(), 0o600))

    def load(self):
        if self.journal.is_symlink() or not self.journal.is_dir():
            raise ValueError('invalid journal directory')
        state = json.loads(current(self.state_file).data)
        if state.get('schema') != 1 or state.get('root') != str(self.root):
            raise ValueError('journal identity mismatch')
        names = [row['name'] for row in state['files']]
        if len(names) != len(set(names)) or not set(names) <= self.allowed:
            raise ValueError('invalid journal scope')
        return state

    def prepare(self, changes, expected):
        if not changes or set(changes) != set(expected) or not set(changes) <= self.allowed:
            raise ValueError('invalid transaction paths')
        with self.lock():
            if self.journal.exists() or self.journal.is_symlink():
                raise ValueError('transaction id already exists')
            snapshots = {name: current(self.target(name)) for name in changes}
            if {name: pin(value) for name, value in snapshots.items()} != expected:
                raise RuntimeError('preflight CAS mismatch')
            self.journal.mkdir(mode=0o700)
            sync_dir(self.journal.parent)
            rows = []
            for index, (name, new) in enumerate(changes.items()):
                old = snapshots[name]
                if old is not None:
                    durable_write(self.journal / f'{index}.before', old)
                if new is not None:
                    durable_write(self.journal / f'{index}.after', new)
                rows.append({'name': name, 'before': pin(old), 'after': pin(new)})
            state = {'schema': 1, 'root': str(self.root), 'phase': 'prepared', 'files': rows}
            self.write_state(state)
            return state

    def replace(self, row, index, direction):
        name = row['name']
        want = row[direction]
        destination = self.target(name)
        live = pin(current(destination))
        if live == want:
            return
        if live not in (row['before'], row['after']):
            raise RuntimeError(f'file changed outside transaction: {name}')
        if want is None:
            destination.unlink()
            sync_dir(destination.parent)
        else:
            saved = current(self.journal / f'{index}.{direction}')
            if pin(saved) != want:
                raise RuntimeError(f'journal checksum mismatch: {name}')
            durable_write(self.target(name, create=True), saved)
        if pin(current(destination)) != want:
            raise RuntimeError(f'readback failed: {name}')

    def apply(self, after_write=None):
        with self.lock():
            state = self.load()
            if state['phase'] != 'prepared':
                raise RuntimeError('expected a fresh prepared transaction')
            for row in state['files']:
                if pin(current(self.target(row['name']))) != row['before']:
                    raise RuntimeError('CAS mismatch before apply')
            self.write_state({**state, 'phase': 'applying'})
            for i, row in enumerate(state['files']):
                self.replace(row, i, 'after')
                if after_write:
                    after_write(i)
            self.write_state({**state, 'phase': 'applied'})
            return self.load()

    def commit(self, health_ok):
        with self.lock():
            state = self.load()
            if state['phase'] != 'applied' or health_ok is not True:
                raise RuntimeError('commit requires a completed apply and positive health')
            if any(pin(current(self.target(row['name']))) != row['after'] for row in state['files']):
                raise RuntimeError('CAS mismatch before commit')
            self.write_state({**state, 'phase': 'committed'})
            return self.load()

    def rollback(self):
        with self.lock():
            state = self.load()
            if state['phase'] == 'rolled-back':
                return state
            if state['phase'] == 'prepared':
                self.write_state({**state, 'phase': 'rolled-back'})
                return self.load()
            if state['phase'] not in ('applying', 'applied', 'committed', 'rolling-back'):
                raise RuntimeError('unknown transaction state')
            for row in state['files']:
                if pin(current(self.target(row['name']))) not in (row['before'], row['after']):
                    raise RuntimeError(f'rollback CAS mismatch: {row["name"]}')
            self.write_state({**state, 'phase': 'rolling-back'})
            for i in reversed(range(len(state['files']))):
                self.replace(state['files'][i], i, 'before')
            self.write_state({**state, 'phase': 'rolled-back'})
            return self.load()
