"""Safe, explicitly sourced recovery plans for an EDL preparation session.

``session`` mode rolls back exactly the backups made by this session. It makes
no claim that those bytes are stock. ``stock`` mode is deliberately separate:
the operator supplies a serial-bound manifest naming user-supplied
claimed-original files. This tool verifies bytes and rejects known engineering
ABLs, but cannot cryptographically prove external provenance. Both modes are
plan-first and default to preserving userdata.
"""
import hashlib
import json
from pathlib import Path
import re
import time

import edl
import images
import routes

SECTOR = edl.SECTOR
BOOT_NAMES = ('devinfo', 'abl_a', 'abl_b')
BACKUP_FILES = {name: name + '.bin' for name in (*BOOT_NAMES, 'userdata')}
SHA256 = re.compile(r'^[0-9a-f]{64}$')


class RestoreError(RuntimeError):
    """The selected rollback sources are incomplete, unverified, or unsafe."""


def _digest_file(path):
    return edl.digest_file(path)


def _read_receipt(session):
    receipt_path = Path(session) / 'receipt.json'
    if not receipt_path.is_file():
        raise RestoreError('session receipt not found: ' + str(receipt_path))
    try:
        receipt = json.loads(receipt_path.read_text())
    except (OSError, ValueError) as error:
        raise RestoreError('session receipt is not readable JSON: ' + str(receipt_path)) from error
    if not isinstance(receipt, dict) or not str(receipt.get('mode') or '').startswith('engineering-preparation'):
        raise RestoreError('session is not an engineering preparation session')
    return receipt_path, receipt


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
    if any(not isinstance(entry[x], int) or entry[x] < 0
           for x in ('lun', 'first', 'sectors', 'bytes')) or entry['bytes'] != entry['sectors'] * SECTOR:
        raise RestoreError('session backup is malformed: ' + BACKUP_FILES[name])
    return entry


def _geometry(receipt, name, recorded):
    geometry = receipt.get('geometry') or {}
    extent = geometry.get('userdata') if name == 'userdata' else (geometry.get('extents') or {}).get(name)
    if not isinstance(extent, list) or extent != [recorded['lun'], recorded['first'], recorded['sectors']]:
        raise RestoreError('receipt geometry disagrees with the backup record: ' + BACKUP_FILES[name])


def _entry(source, expected_sha, recorded):
    source = Path(source)
    if not source.is_file():
        raise RestoreError('missing rollback source: ' + str(source))
    actual = _digest_file(source)
    if source.stat().st_size != recorded['bytes'] or actual != expected_sha:
        raise RestoreError('rollback source does not match its pinned digest: ' + source.name)
    return {'name': source.name, 'source': str(source.resolve()), 'sha256': actual,
            'bytes': source.stat().st_size, 'lun': recorded['lun'],
            'first': recorded['first'], 'sectors': recorded['sectors']}


def _load_stock_manifest(original_manifest, serial):
    base = None
    if isinstance(original_manifest, (str, Path)):
        manifest_path = Path(original_manifest)
        try:
            original_manifest = json.loads(manifest_path.read_text())
        except (OSError, ValueError) as error:
            raise RestoreError('original manifest is not readable JSON') from error
        base = manifest_path.resolve().parent
    if not isinstance(original_manifest, dict):
        raise RestoreError('stock restore needs an original_manifest JSON object')
    if (original_manifest.get('schema') != 1 or original_manifest.get('kind') != 'stock-backup'
            or original_manifest.get('serial') != serial):
        raise RestoreError('original manifest must be schema 1 stock-backup for this session serial')
    sources = original_manifest.get('sources')
    if not isinstance(sources, dict) or any(name not in sources for name in BOOT_NAMES):
        raise RestoreError('original manifest must provide devinfo, abl_a and abl_b sources')
    normalized = {}
    for name, entry in sources.items():
        if not isinstance(entry, dict):
            normalized[name] = entry
            continue
        copied = dict(entry)
        source = copied.get('source')
        if base is not None and isinstance(source, str) and not Path(source).is_absolute():
            copied['source'] = str(base / source)
        normalized[name] = copied
    return normalized


def _known_engineering_abl_digests(receipt):
    """Return pinned engineering ABL hashes from shipped and session metadata."""
    known = set()
    default = images.DEFAULT_MANIFEST.get('materials', {}).get('abl-factory.img', {})
    if isinstance(default.get('sha256'), str) and SHA256.match(default['sha256']):
        known.add(default['sha256'])
    self_built = routes.manifest_for_route(routes.SELF_BUILT_ROUTE)
    for item in self_built.get('materials', {}).values():
        if item.get('partition') == 'abl' and isinstance(item.get('sha256'), str) and SHA256.match(item['sha256']):
            known.add(item['sha256'])
    materials = receipt.get('materials')
    if isinstance(materials, dict):
        # Current receipts nest metadata under items; early receipts used direct entries.
        candidates = materials.get('items') if isinstance(materials.get('items'), dict) else materials
        item = candidates.get('abl-factory.img') if isinstance(candidates, dict) else None
        if isinstance(item, dict) and isinstance(item.get('sha256'), str) and SHA256.match(item['sha256']):
            known.add(item['sha256'])
    if receipt.get('route') == routes.SELF_BUILT_ROUTE:
        # The self-built route derives its engineering ABL in-session; that hash
        # must never be accepted as a stock restore source.
        derived = receipt.get('abl_derived')
        candidates = ([derived.get('derived_sha256')] if isinstance(derived, dict) else [])
        candidates.append(receipt.get('abl_sha256'))
        for value in candidates:
            if isinstance(value, str) and SHA256.match(value):
                known.add(value)
    return known


def _plan_sha(entries, receipt_sha, mode, include_userdata):
    stable = {'mode': mode, 'receipt_sha256': receipt_sha, 'include_userdata': include_userdata,
              # Source locations are part of the selected source set; only the
              # runtime-only Path helper is excluded from the deterministic plan.
              'entries': {key: {field: value for field, value in entry.items() if field != 'path'}
                          for key, entry in sorted(entries.items())}}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def load_plan(session, abl_a=None, abl_a_sha256=None, mode='session', include_userdata=False,
              original_manifest=None):
    """Build a non-writing, source-verified session or stock recovery plan."""
    if mode not in ('session', 'stock'):
        raise RestoreError('restore mode must be session or stock')
    if abl_a is not None or abl_a_sha256 is not None:
        raise RestoreError('explicit abl_a overrides are retired; use stock original_manifest')
    session = Path(session)
    receipt_path, receipt = _read_receipt(session)
    backups = receipt.get('backup')
    if not isinstance(backups, dict):
        raise RestoreError('session receipt backup record is not an object')
    names = list(BOOT_NAMES) + (['userdata'] if include_userdata else [])
    entries = {}
    stock_sources = _load_stock_manifest(original_manifest, receipt.get('serial')) if mode == 'stock' else None
    engineering_abl = _known_engineering_abl_digests(receipt) if mode == 'stock' else set()
    for name in names:
        recorded = _recorded(backups, name)
        _geometry(receipt, name, recorded)
        if mode == 'session':
            source, expected = session / BACKUP_FILES[name], recorded['sha256']
        else:
            supplied = stock_sources.get(name)
            if not isinstance(supplied, dict) or not isinstance(supplied.get('source'), str) or not SHA256.match(supplied.get('sha256', '')):
                raise RestoreError('original manifest source is malformed: ' + name)
            source, expected = supplied['source'], supplied['sha256']
        entries[name] = _entry(source, expected, recorded)
        if mode == 'stock' and name in ('abl_a', 'abl_b') and entries[name]['sha256'] in engineering_abl:
            raise RestoreError('stock restore source matches known engineering ABL: ' + name)
    receipt_sha = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    result_mode = 'stock-restore' if mode == 'stock' else 'session-rollback'
    return {'session': str(session.resolve()), 'receipt_sha256': receipt_sha,
            'serial': receipt.get('serial'), 'profile': receipt.get('profile'),
            'mode': result_mode, 'userdata_skipped': not include_userdata,
            'entries': entries, 'plan_sha256': _plan_sha(entries, receipt_sha, result_mode, include_userdata)}


def plan_entries(plan):
    return {name: dict(entry, path=Path(entry['source'])) for name, entry in plan['entries'].items()}


def _write_receipt(session, entry):
    (Path(session) / 'receipt.json').write_text(json.dumps(entry, ensure_ascii=False, indent=2, sort_keys=True) + '\n')


def _verify_plan_sources(plan, entries):
    include_userdata = not plan.get('userdata_skipped', False)
    expected = _plan_sha(entries, plan.get('receipt_sha256'), plan.get('mode'), include_userdata)
    if plan.get('plan_sha256') != expected:
        raise RestoreError('restore plan digest does not match selected sources')
    for name, item in entries.items():
        if not item['path'].is_file() or item['path'].stat().st_size != item['bytes'] or _digest_file(item['path']) != item['sha256']:
            raise RestoreError('restore source changed before device access: ' + name)


def run_restore(plan, output, target, loader, reset=True, include_userdata=False, start=None, log=None):
    """Verify a plan afresh, then restore its selected partitions in one session."""
    started = time.time()
    entries = plan_entries(plan)
    if plan.get('mode') not in ('session-rollback', 'stock-restore'):
        raise RestoreError('restore plan has an unknown mode')
    if plan.get('serial') != target.serial:
        raise RestoreError('restore plan serial does not match selected target')
    if include_userdata != (not plan.get('userdata_skipped', False)):
        raise RestoreError('include_userdata must match the planned selection')
    writes = list(BOOT_NAMES) + (['userdata'] if include_userdata else [])
    if any(name not in entries for name in writes):
        raise RestoreError('restore plan has no source for selected partitions')
    _verify_plan_sources(plan, entries)
    output = Path(output)
    if output.exists():
        raise RestoreError('session directory already exists: ' + str(output))
    output.mkdir(mode=0o700, parents=True)
    entry = {'schema': 3, 'mode': plan['mode'], 'target': target.as_dict() if hasattr(target, 'as_dict') else dict(target),
             'serial': target.serial, 'plan': plan['session'], 'plan_sha256': plan['plan_sha256'],
             'receipt_sha256': plan['receipt_sha256'], 'userdata_skipped': not include_userdata,
             'boot_verification': {'status': 'pending'},
             'sources': {name: {'sha256': item['sha256'], 'bytes': item['bytes']} for name, item in entries.items()},
             'current': {}, 'writes': {}, 'stages': []}

    def stage(name, detail=None):
        row = {'stage': name, 'at': round(time.time() - started, 2)}
        if detail is not None:
            row['detail'] = detail
        entry['stages'].append(row)
        _write_receipt(output, entry)
        if log:
            log('[%7.2fs] %s' % (row['at'], name))

    handle = None
    failure = None
    try:
        handle = (start or edl.start_session)(loader, target)
        entry['sahara'], entry['configure'] = handle.receipt.get('sahara', {}), handle.receipt.get('configure', {})
        stage('sahara-verified', target.serial)
        gpts = edl.read_gpts(handle.firehose, output)
        live = edl.boot_geometry(gpts)
        for name in BOOT_NAMES:
            if list(live[name]) != [entries[name][x] for x in ('lun', 'first', 'sectors')]:
                raise RestoreError('live GPT geometry for %s differs from selected plan' % name)
        if include_userdata:
            live_user = edl.gpt_partitions(gpts[0]).get('userdata')
            if live_user != (entries['userdata']['first'], entries['userdata']['sectors']):
                raise RestoreError('live userdata geometry differs from selected plan')
        stage('geometry-validated')
        for name in BOOT_NAMES:
            item = entries[name]
            entry['current'][name] = edl.digest(edl.read_exact(handle.firehose, item['lun'], item['first'], item['sectors'], output / ('current-' + name + '.bin')))
        stage('current-snapshot')
        for name in writes:
            item = entries[name]
            edl.write_verified(handle.firehose, item['lun'], item['first'], item['sectors'], item['path'], item['sha256'], entry, name, output)
            stage('written', name)
    except Exception as error:
        failure = error
        entry['error'] = '%s: %s' % (type(error).__name__, error)
        stage('failed', entry['error'])
        raise
    finally:
        try:
            should_reset = bool(reset and (failure is None or entry['writes']))
            entry['reset_skipped'] = not should_reset
            if handle is not None and handle.uploaded and handle.firehose is not None and getattr(handle.firehose, 'reset_allowed', True) and should_reset:
                entry['reset_ack'] = handle.firehose.reset()
                stage('reset-requested', entry['reset_ack'])
        finally:
            entry['ok'] = failure is None
            entry['finished'] = round(time.time() - started, 1)
            _write_receipt(output, entry)
            if handle is not None:
                handle.close()
    return entry
