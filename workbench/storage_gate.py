"""Fail-closed /data capacity accounting for camera package transactions.

The reservation is deliberately independent of a package version: callers pass
the exact files they are about to stage, and archives are inspected with bounded
streaming reads only.  This module performs no device I/O.
"""
from __future__ import annotations

import gzip
import os
from pathlib import Path
import stat
import tarfile

from file_transaction import File


MIB = 1024 * 1024
MIN_FREE_BYTES = 16 * MIB
MIN_FREE_INODES = 64
# Kept in the staging estimate, rather than evaluate_storage(), so an empty
# stage has the documented exact 16 MiB boundary.
DURABLE_WRITE_MARGIN_BYTES = 2 * MIB
DURABLE_JOURNAL_COPIES = 2  # before + after snapshots
TEMPORARY_WRITE_COPIES = 1
MAX_SOURCE_BYTES = 32 * MIB
MAX_ARCHIVE_BYTES = 64 * MIB
MAX_ARCHIVE_MEMBERS = 4096
MAX_UNPACKED_ARCHIVE_BYTES = 256 * MIB


def _nonnegative_int(value):
    return type(value) is int and value >= 0


def evaluate_storage(storage: dict, staging_bytes: int, pending: bool,
                     staging_files: int = 0, *, recovery: bool = False) -> dict:
    """Return a complete, fail-closed capacity decision.

    ``recovery`` is explicit because a pending journal normally blocks a new
    transaction.  Recovery may use its deliberately minimal staged payload,
    but it never bypasses byte or inode reservations.
    """
    free_bytes = storage.get('data_free_bytes') if isinstance(storage, dict) else None
    free_inodes = storage.get('data_free_inodes') if isinstance(storage, dict) else None
    required_bytes = MIN_FREE_BYTES + (staging_bytes if _nonnegative_int(staging_bytes) else 0)
    required_inodes = MIN_FREE_INODES + (staging_files if _nonnegative_int(staging_files) else 0)
    output = {'ok': False, 'required_bytes': required_bytes,
              'required_inodes': required_inodes, 'reason': 'unavailable',
              'free_bytes': free_bytes, 'free_inodes': free_inodes,
              'pending': pending}
    if pending is True and recovery is False:return {**output,'reason':'pending'}
    if not isinstance(storage, dict) or not _nonnegative_int(free_bytes) or not _nonnegative_int(free_inodes):
        return output
    if not _nonnegative_int(staging_bytes) or not _nonnegative_int(staging_files) or type(pending) is not bool or type(recovery) is not bool:
        return output
    if pending and not recovery:
        return {**output, 'reason': 'pending'}
    if free_bytes < required_bytes:
        return {**output, 'reason': 'insufficient-bytes'}
    if free_inodes < required_inodes:
        return {**output, 'reason': 'insufficient-inodes'}
    return {**output, 'ok': True, 'reason': 'ok'}


def _path_size(path: Path, limit: int, label: str) -> int:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size < 0 or info.st_size > limit:
        raise ValueError(f'{label} must be a regular file within the storage accounting limit')
    return info.st_size


def _file_size(value, label: str) -> int:
    if isinstance(value, File):
        if len(value.data) > MAX_SOURCE_BYTES:
            raise ValueError(f'{label} exceeds the storage accounting limit')
        return len(value.data)
    if isinstance(value, Path):
        return _path_size(value, MAX_SOURCE_BYTES, label)
    raise ValueError(f'{label} is not a supported staged file')


def _archive_members(path: Path) -> tuple[int, int]:
    """Return bounded (unpacked bytes, regular-file count) without extraction."""
    _path_size(path, MAX_ARCHIVE_BYTES, 'archive')
    unpacked = members = 0
    try:
        with path.open('rb') as raw, gzip.GzipFile(fileobj=raw) as zipped, tarfile.open(fileobj=zipped, mode='r|') as archive:
            for member in archive:
                if member.issym() or member.islnk() or member.isdev() or member.isfifo() or member.size < 0:
                    raise ValueError('unsafe archive member in storage accounting')
                if member.isfile():
                    members += 1
                    unpacked += member.size
                    if members > MAX_ARCHIVE_MEMBERS or unpacked > MAX_UNPACKED_ARCHIVE_BYTES:
                        raise ValueError('archive exceeds the storage accounting limit')
    except (OSError, EOFError, tarfile.TarError) as error:
        raise ValueError('archive cannot be safely inspected for storage accounting') from error
    return unpacked, members


def estimate_transaction(files: dict, archives=(), installed_bytes: int = 0, *, recovery=False, recovery_temp_bytes=0) -> dict:
    """Estimate an operation from exact stage inputs, without unpacking archives.

    The result separates staged inputs from conservative unpacked and durable
    transaction costs so UI callers can explain the reservation.
    """
    if not isinstance(files, dict) or not files or not _nonnegative_int(installed_bytes):
        raise ValueError('invalid storage transaction inputs')
    archives = tuple(archives)
    staged = 0
    for name, value in files.items():
        if not isinstance(name, str) or not name or '/' in name or '\\' in name:
            raise ValueError('invalid staged file name')
        staged += _file_size(value, name)
    if type(recovery) is not bool or not _nonnegative_int(recovery_temp_bytes):raise ValueError('invalid recovery budget')
    if recovery and archives:raise ValueError('recovery cannot stage new install archives')
    archive_bytes = unpacked = archive_files = 0
    for item in archives:
        path = Path(item)
        archive_bytes += _path_size(path, MAX_ARCHIVE_BYTES, 'archive')
        size, count = _archive_members(path)
        unpacked += size
        archive_files += count
    # Installed bytes are an optional caller-provided lower bound for the
    # before journal; unpacked content is required for the after journal.
    before = max(installed_bytes, unpacked)
    after = unpacked
    temporary = max(before, after)
    journal = DURABLE_JOURNAL_COPIES * (before + after)
    if recovery:
        before=after=journal=0
        temporary=recovery_temp_bytes
    included_paths={v.resolve() for v in files.values() if isinstance(v,Path)}
    included_archives=sum(p.stat().st_size for p in map(Path,archives) if p.resolve() in included_paths)
    extra_archives=sum(1 for p in map(Path,archives) if p.resolve() not in included_paths)
    estimated = staged + archive_bytes - included_archives + unpacked + journal + temporary + DURABLE_WRITE_MARGIN_BYTES
    staged_files = len(files) + extra_archives + 4 * archive_files + 3
    request_bytes = _file_size(files['request.json'], 'request.json') if 'request.json' in files else 0
    return {'estimated_staging_bytes': estimated, 'estimated_staging_files': staged_files,
            'staged_support_bytes': staged-request_bytes-included_archives, 'support_bytes': staged-request_bytes-included_archives,
            'request_bytes': request_bytes, 'staged_archive_bytes': archive_bytes, 'archive_bytes': archive_bytes,
            'unpacked_archive_bytes': unpacked,
            'archive_member_files': archive_files, 'journal_before_bytes': before,
            'journal_after_bytes': after, 'temporary_write_bytes': temporary,
            'durable_journal_bytes': journal, 'margin_bytes': DURABLE_WRITE_MARGIN_BYTES}
