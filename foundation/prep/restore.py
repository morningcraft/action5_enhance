"""Return the Action 5 Pro boot state to stock from a local session backup.

Sources are the verified backups of one engineering-preparation session on the
same camera: ``devinfo``, ``abl_b`` and ``userdata`` come from that session,
``abl_a`` comes from the session only when its backup is demonstrably the stock
image.  Because the preparation session only writes an ABL slot that differs
from the factory image, a slot-A session backup equal to the factory ABL is an
engineering image, not an original one; in that case (and for old sessions that
do not record the factory digest) the caller must pass the camera's own original
slot-A image together with its SHA-256.  No stock digest is hardcoded here.

Writes run read -> verify -> write -> readback -> reset in one 9008 session and
stop at the first failure.
"""
import hashlib
import json
from pathlib import Path
import re
import time

import edl

SECTOR = edl.SECTOR
BOOT_NAMES = ('devinfo', 'abl_a', 'abl_b')
BACKUP_FILES = {name: name + '.bin' for name in (*BOOT_NAMES, 'userdata')}
SHA256 = re.compile(r'^[0-9a-f]{64}$')


class RestoreError(RuntimeError):
    """The rollback sources are incomplete, unverified or do not fit the camera."""


def _digest_file(path):
    return edl.digest_file(path)


def _recorded(backups, name):
    entry = backups.get(BACKUP_FILES[name])
    if not isinstance(entry, dict):
        raise RestoreError('session backup does not record ' + BACKUP_FILES[name])
    if entry.get('twice') is not True:
        raise RestoreError('session backup was not read twice: ' + BACKUP_FILES[name])
    for field in ('sha256', 'lun', 'first', 'sectors', 'bytes'):
        if field not in entry:
            raise RestoreError('session backup lacks %s for %s' % (field, BACKUP_FILES[name]))
    if not isinstance(entry['sha256'], str) or not SHA256.match(entry['sha256']):
        raise RestoreError('session backup digest is malformed: ' + BACKUP_FILES[name])
    for field in ('lun', 'first', 'sectors', 'bytes'):
        if not isinstance(entry[field], int) or entry[field] < 0:
            raise RestoreError('session backup %s is malformed: %s' % (field, BACKUP_FILES[name]))
    if entry['bytes'] != entry['sectors'] * SECTOR:
        raise RestoreError('session backup byte size disagrees with its sectors: ' + BACKUP_FILES[name])
    return entry


def _source_entry(session, name, recorded, geometry=None):
    path = Path(session) / BACKUP_FILES[name]
    if not path.is_file():
        raise RestoreError('missing rollback source: ' + str(path))
    size = path.stat().st_size
    actual = _digest_file(path)
    if size != recorded['bytes'] or actual != recorded['sha256']:
        raise RestoreError('rollback source does not match the recorded backup: ' + path.name)
    if geometry is not None and list(geometry) != [recorded['lun'], recorded['first'], recorded['sectors']]:
        raise RestoreError('receipt geometry disagrees with the backup record: ' + path.name)
    return {'name': BACKUP_FILES[name], 'source': str(path.resolve()),
            'sha256': actual, 'bytes': size, 'lun': recorded['lun'],
            'first': recorded['first'], 'sectors': recorded['sectors']}


def load_plan(session, abl_a=None, abl_a_sha256=None):
    """Validate one session's rollback sources and return the restore plan.

    Raises :class:`RestoreError` rather than writing anything when a source is
    missing, was not read twice, changed after the session, or when the original
    slot-A ABL cannot be identified.
    """
    session = Path(session)
    receipt_path = session / 'receipt.json'
    if not receipt_path.is_file():
        raise RestoreError('session receipt not found: ' + str(receipt_path))
    try:
        receipt = json.loads(receipt_path.read_text())
    except (OSError, ValueError) as error:
        raise RestoreError('session receipt is not readable JSON: ' + str(receipt_path)) from error
    if not isinstance(receipt, dict):
        raise RestoreError('session receipt is not an object')
    mode = str(receipt.get('mode') or '')
    if not mode.startswith('engineering-preparation'):
        raise RestoreError('session is not an engineering preparation session: ' + mode)
    backups = receipt.get('backup') or {}
    geometry = receipt.get('geometry') or {}
    if not isinstance(backups, dict):
        raise RestoreError('session receipt backup record is not an object')
    if not isinstance(geometry, dict):
        raise RestoreError('session receipt geometry record is not an object')
    extents = geometry.get('extents') or {}
    if not isinstance(extents, dict):
        raise RestoreError('session receipt extents record is not an object')
    plan_entries = {}
    for name in ('devinfo', 'abl_b'):
        recorded = _recorded(backups, name)
        expected_geometry = extents.get(name)
        plan_entries[name] = _source_entry(session, name, recorded, expected_geometry)

    recorded_a = _recorded(backups, 'abl_a')
    session_a = _source_entry(session, 'abl_a', recorded_a, extents.get('abl_a'))
    factory = (receipt.get('materials') or {}).get('abl-factory.img') or {}
    factory_sha = factory.get('sha256') if isinstance(factory.get('sha256'), str) else None
    if abl_a is not None:
        if not abl_a_sha256 or not SHA256.match(abl_a_sha256):
            raise RestoreError('an explicit --abl-a image needs --abl-a-sha256 (lowercase SHA-256)')
        path = Path(abl_a)
        if not path.is_file():
            raise RestoreError('explicit slot-A source not found: ' + str(path))
        if path.stat().st_size != recorded_a['bytes']:
            raise RestoreError('explicit slot-A source has the wrong size')
        actual = _digest_file(path)
        if actual != abl_a_sha256:
            raise RestoreError('explicit slot-A source does not match the supplied SHA-256')
        if factory_sha and actual == factory_sha:
            raise RestoreError('explicit slot-A source is the engineering ABL, not the original')
        plan_entries['abl_a'] = {'name': path.name, 'source': str(path.resolve()),
                                 'sha256': actual, 'bytes': path.stat().st_size,
                                 'lun': recorded_a['lun'], 'first': recorded_a['first'],
                                 'sectors': recorded_a['sectors']}
    elif factory_sha and session_a['sha256'] != factory_sha:
        plan_entries['abl_a'] = session_a
    else:
        raise RestoreError(
            'session slot-A backup is the engineering ABL (or the factory digest is not recorded); '
            'pass --abl-a PATH --abl-a-sha256 HEX with the camera\'s original slot-A image')

    userdata_geometry = geometry.get('userdata')
    if BACKUP_FILES['userdata'] in backups:
        recorded = _recorded(backups, 'userdata')
        entry = _source_entry(session, 'userdata', recorded, userdata_geometry)
        if entry['lun'] != 0:
            raise RestoreError('userdata backup is not on LUN 0')
        plan_entries['userdata'] = entry

    receipt_digest = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    summary = {'session': str(session.resolve()), 'receipt_sha256': receipt_digest,
               'serial': receipt.get('serial'), 'profile': receipt.get('profile'),
               'entries': {name: {'name': entry['name'], 'source': entry['source'],
                                  'sha256': entry['sha256'], 'bytes': entry['bytes'],
                                  'lun': entry['lun'], 'first': entry['first'],
                                  'sectors': entry['sectors']}
                           for name, entry in plan_entries.items()}}
    return summary


def plan_entries(plan):
    """Return the plan entries as a name -> entry mapping with Path sources."""
    return {name: dict(entry, path=Path(entry['source'])) for name, entry in plan['entries'].items()}


def _write_receipt(session, entry):
    (Path(session) / 'receipt.json').write_text(
        json.dumps(entry, ensure_ascii=False, indent=2, sort_keys=True) + '\n')


def run_restore(plan, output, target, loader, reset=True, include_userdata=True,
                start=None, log=None):
    """Restore every planned partition in one 9008 session and verify each write.

    ``loader`` is the signed UFS Firehose programmer; restore still needs it to
    open a Sahara session even though the partition sources come from the
    session backup.
    """
    started = time.time()
    entries = plan_entries(plan)
    if 'devinfo' not in entries or 'abl_a' not in entries or 'abl_b' not in entries:
        raise RestoreError('restore plan is missing a boot partition')
    writes = ['devinfo', 'abl_a', 'abl_b', 'userdata']
    if not include_userdata:
        writes.remove('userdata')
    missing = [name for name in writes if name not in entries]
    if missing:
        raise RestoreError('restore plan has no source for: ' + ', '.join(missing))
    output = Path(output)
    if output.exists():
        raise RestoreError('session directory already exists: ' + str(output))
    output.mkdir(mode=0o700, parents=True)
    entry = {'schema': 2, 'mode': 'stock-restore',
             'target': target.as_dict() if hasattr(target, 'as_dict') else dict(target),
             'serial': target.serial, 'plan': plan['session'],
             'receipt_sha256': plan.get('receipt_sha256'),
             'sources': {name: {'sha256': item['sha256'], 'bytes': item['bytes']}
                         for name, item in entries.items()},
             'current': {}, 'writes': {}, 'stages': []}

    def stage(name, detail=None):
        row = {'stage': name, 'at': round(time.time() - started, 2)}
        if detail is not None:
            row['detail'] = detail
        entry['stages'].append(row)
        _write_receipt(output, entry)
        if log:
            log('[%7.2fs] %s%s' % (row['at'], name, (': %s' % (detail,)) if detail else ''))

    handle = None
    failure = None
    try:
        handle = (start or edl.start_session)(loader, target)
        entry['sahara'] = handle.receipt.get('sahara', {})
        entry['configure'] = handle.receipt.get('configure', {})
        firehose = handle.firehose
        stage('sahara-verified', target.serial)
        gpts = edl.read_gpts(firehose, output)
        live = edl.boot_geometry(gpts)
        for name in BOOT_NAMES:
            expected = [entries[name]['lun'], entries[name]['first'], entries[name]['sectors']]
            if list(live[name]) != expected:
                raise RestoreError('live GPT geometry for %s differs from the recorded session; '
                                   'refusing to write' % name)
        if 'userdata' in writes:
            live_userdata = edl.gpt_partitions(gpts[0]).get('userdata')
            expected = (entries['userdata']['first'], entries['userdata']['sectors'])
            if live_userdata != expected:
                raise RestoreError('live userdata geometry differs from the recorded session; '
                                   'refusing to write')
        stage('geometry-validated', {name: list(value) for name, value in live.items()})
        for name in BOOT_NAMES:
            entry['current'][name] = edl.digest(
                edl.read_exact(firehose, entries[name]['lun'], entries[name]['first'],
                               entries[name]['sectors'], output / ('current-' + name + '.bin')))
        stage('current-snapshot', entry['current'])
        for name in writes:
            item = entries[name]
            edl.write_verified(firehose, item['lun'], item['first'], item['sectors'],
                               item['path'], item['sha256'], entry, name, output)
            stage('written', name)
    except Exception as error:  # noqa: BLE001 - recorded and re-raised; the session stops
        failure = error
        entry['error'] = '%s: %s' % (type(error).__name__, error)
        stage('failed', entry['error'])
        raise
    finally:
        try:
            wrote_something = bool(entry['writes'])
            should_reset = bool(reset and (failure is None or wrote_something))
            entry['reset_skipped'] = not should_reset
            if (handle is not None and handle.uploaded and handle.firehose is not None
                    and getattr(handle.firehose, 'reset_allowed', True) and should_reset):
                entry['reset_ack'] = handle.firehose.reset()
                stage('reset-requested', entry['reset_ack'])
        finally:
            entry['ok'] = failure is None
            entry['finished'] = round(time.time() - started, 1)
            _write_receipt(output, entry)
            if handle is not None:
                handle.close()
    return entry
