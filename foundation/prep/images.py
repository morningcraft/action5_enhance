"""User-supplied engineering materials: locate, verify, and never bundle.

The legacy preparation session needs a factory ABL, a signed UFS Firehose
loader and a pinned devinfo override; ``userdata`` is opt-in.  The self-built
route needs only the Firehose loader: its ABL candidate is derived on the host
from the twice-read stock ``abl_a`` backup (``abl_derive.py``), so no candidate
image is shipped or requested as material.

They stay on the user's disk (``A5_IMAGES_DIR``); every supplied file is pinned
and verified before it can be selected.

No image, loader, ABL, userdata dump or private backup is stored here.  The
manifest is identity metadata only: if a single byte differs, or a file is
missing, preparation stops before a 9008 session is opened.
"""
import hashlib
import json
import os
from pathlib import Path

import routes

SECTOR = 4096
MANIFEST_ENV = 'A5_PREP_MANIFEST'
SCHEMA = 1

# Identity pins for the documented engineering material set.  These are hashes,
# not payloads: the four files themselves are user-supplied.
DEFAULT_MANIFEST = {
    'schema': SCHEMA,
    'model': 'qcs8550_ac204',
    'baseline': 'ac204-b4deabe-5.15.123-ab602',
    'materials': {
        'devinfo_unlocked.bin': {
            'sha256': 'add6658cf052b8e7fae08bf4e06d7bcf6b7b2b1ce0f503dccac4e77f430a5bde',
            'bytes': 4096, 'partition': 'devinfo', 'sectors': 1},
        'abl-factory.img': {
            'sha256': '658af73f3319af4c07c733fe6ad184f68c299b678819815bbdacbaaff3b12466',
            'bytes': 1048576, 'partition': 'abl', 'sectors': 256},
        'userdata.img': {
            'sha256': '41b4cf2c360c3283a1aa7b176c1f289b639d5bb3cba1b41cb883fa6cecc6d78d',
            'bytes': 104333312, 'partition': 'userdata', 'sectors': 25472},
        'prog_ufs_firehose_sm8550.elf': {
            'sha256': '789cc41fba750fd159308a7f7ecc3804de86912016669e5792c99d9c2f91d268',
            'bytes': 1768340, 'partition': None},
    },
}

PARTITIONS = ('devinfo', 'abl', 'userdata')
ALWAYS_REQUIRED = frozenset(('abl-factory.img', 'prog_ufs_firehose_sm8550.elf'))
DEVINFO_OVERRIDE = 'devinfo_unlocked.bin'
USERDATA_IMAGE = 'userdata.img'


class MaterialError(RuntimeError):
    """The material directory is missing, incomplete or not the pinned bytes."""


def _digest_file(path):
    checksum = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(128 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def load_manifest(path=None, manifest=None):
    """Return a validated manifest dict from memory, a path, or the environment."""
    override = str(path) if path else os.environ.get(MANIFEST_ENV)
    if manifest is not None:
        data = manifest
    elif override:
        target = Path(override)
        try:
            data = json.loads(target.read_bytes())
        except FileNotFoundError as error:
            raise MaterialError('material manifest not found: ' + str(target)) from error
        except (OSError, ValueError) as error:
            raise MaterialError('material manifest is not readable JSON: ' + str(target)) from error
    else:
        data = DEFAULT_MANIFEST
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise MaterialError('material manifest schema mismatch (expected %d)' % SCHEMA)
    materials = data.get('materials')
    if not isinstance(materials, dict) or not materials:
        raise MaterialError('material manifest defines no materials')
    for name, item in materials.items():
        if not isinstance(item, dict):
            raise MaterialError('material entry is not an object: ' + name)
        sha = item.get('sha256')
        size = item.get('bytes')
        partition = item.get('partition')
        if not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha):
            raise MaterialError('material entry needs a lowercase SHA-256: ' + name)
        if not isinstance(size, int) or size <= 0:
            raise MaterialError('material entry needs a positive byte size: ' + name)
        if partition is not None and partition not in PARTITIONS:
            raise MaterialError('material partition must be one of %s: %s'
                                % ('/'.join(PARTITIONS), name))
        if partition is not None:
            sectors = item.get('sectors')
            if not isinstance(sectors, int) or sectors <= 0 or sectors * SECTOR != size:
                raise MaterialError('material size must equal sectors x %d: %s' % (SECTOR, name))
    if not any(item.get('partition') is None for item in materials.values()):
        raise MaterialError('material manifest must define exactly one Firehose loader')
    return data


def _check_model(manifest, profile):
    expected = manifest.get('model')
    actual = (profile or {}).get('model')
    if expected and actual and expected != actual:
        raise MaterialError('materials are pinned for model %s, current profile is %s'
                            % (expected, actual))


def locate(directory, manifest=None):
    """Return the paths of the manifest materials that exist under ``directory``."""
    spec = load_manifest(manifest=manifest)
    directory = Path(directory)
    return {name: directory / name for name in spec['materials']
            if (directory / name).is_file()}


def _required_names(include_userdata=False, route=None, spec=None):
    """Return material names required for the selected safety mode.

    The self-built route derives its ABL from the device's verified stock backup
    and therefore requires only the Firehose loader.  The default unlock still
    needs a pinned devinfo override until DSH provides the device-specific
    generation contract.  This is intentionally explicit: optional-on-disk does
    not mean safe-to-invent.
    """
    if route == routes.SELF_BUILT_ROUTE:
        if include_userdata:
            raise MaterialError('self-built route never permits userdata')
        return {name for name, item in (spec or {}).get('materials', {}).items()
                if item.get('partition') is None}
    names = set(ALWAYS_REQUIRED)
    names.add(DEVINFO_OVERRIDE)
    if include_userdata:
        names.add(USERDATA_IMAGE)
    return names


def _route_manifest(route, manifest):
    if route is None or route == routes.LEGACY_ROUTE:
        return manifest
    if route != routes.SELF_BUILT_ROUTE:
        raise MaterialError('unknown preparation route: ' + str(route))
    if manifest is not None:
        raise MaterialError('self-built route does not accept a manifest override')
    return routes.manifest_for_route(route)


def status(directory, manifest=None, profile=None, include_userdata=False, route=None):
    """Inspect a material directory without raising; used by the JSON bridge."""
    payload = {'directory': str(Path(directory)) if directory else None,
               'ready': False, 'ready_for_default': False, 'ready_for_full': False,
               'required': [], 'missing': [], 'mismatched': [],
               'hashes': {}, 'model': None, 'baseline': None, 'error': None}
    try:
        spec = load_manifest(manifest=_route_manifest(route, manifest))
        _check_model(spec, profile)
    except MaterialError as error:
        payload['error'] = str(error)
        return payload
    payload['model'] = spec.get('model')
    payload['baseline'] = spec.get('baseline')
    names = list(spec['materials'])
    try:
        required_default = _required_names(False, route, spec)
        required_full = (required_default if route == routes.SELF_BUILT_ROUTE
                         else _required_names(True, route, spec))
        payload['required'] = sorted(_required_names(include_userdata, route, spec))
    except MaterialError as error:
        payload['error'] = str(error)
        return payload
    payload['route'] = route or routes.LEGACY_ROUTE
    payload['devinfo_mode'] = (spec.get('devinfo') or {}).get('mode', 'pending-contract')
    payload['devinfo_generation'] = ('target-backup-minimal-unlock'
                                     if payload['devinfo_mode'] == 'minimal-unlock'
                                     else 'pending-contract')
    directory = Path(directory) if directory else None
    if directory is None or not directory.is_dir():
        payload['missing'] = names
        payload['error'] = 'material directory not found'
        return payload
    for name, item in spec['materials'].items():
        path = directory / name
        if not path.is_file():
            payload['missing'].append(name)
            continue
        size = path.stat().st_size
        actual = _digest_file(path)
        payload['hashes'][name] = actual
        if size != item['bytes'] or actual != item['sha256']:
            payload['mismatched'].append(name)
    valid = set(names) - set(payload['missing']) - set(payload['mismatched'])
    # A skipped userdata image cannot block the default no-data-write flow.
    # Every route's required materials (legacy ABL/devinfo, self-built loader)
    # and every supplied material retain their digest requirements.
    default_mismatches = set(payload['mismatched']) - {USERDATA_IMAGE}
    payload['ready_for_default'] = (required_default.issubset(valid)
                                    and not default_mismatches)
    payload['ready_for_full'] = (route != routes.SELF_BUILT_ROUTE
                                 and required_full.issubset(valid)
                                 and not payload['mismatched'])
    payload['ready'] = (payload['ready_for_full'] if include_userdata
                        else payload['ready_for_default'])
    if not payload['ready']:
        payload['error'] = ('materials required for this mode are incomplete or '
                            'do not match the pinned SHA-256')
    return payload


class Materials:
    """Verified material paths and digests for one preparation session."""

    def __init__(self, root, manifest, items):
        self.root = Path(root)
        self.manifest = manifest
        self.items = items
        self.route = manifest.get('route', routes.LEGACY_ROUTE)
        self.devinfo_mode = (manifest.get('devinfo') or {}).get('mode', 'pending-contract')

    @property
    def names(self):
        return sorted(self.items)

    def _loader_entry(self):
        entries = [(name, item) for name, item in self.items.items() if item['partition'] is None]
        if len(entries) != 1:
            raise MaterialError('expected exactly one Firehose loader in the material set')
        return entries[0]

    def loader_path(self):
        return self._loader_entry()[1]['path']

    def loader_sha256(self):
        return self._loader_entry()[1]['sha256']

    def for_partition(self, partition):
        entries = [(name, item) for name, item in self.items.items()
                   if item['partition'] == partition]
        if len(entries) != 1:
            raise MaterialError('expected exactly one material for partition ' + partition)
        name, item = entries[0]
        return {'name': name, 'path': item['path'], 'sha256': item['sha256'],
                'bytes': item['bytes'], 'sectors': item['sectors']}

    def sectors_for(self, partition):
        return self.for_partition(partition)['sectors']

    def receipt(self):
        """Identity-only record written into a session receipt (no source paths)."""
        return {'model': self.manifest.get('model'),
                'baseline': self.manifest.get('baseline'),
                'route': self.route, 'devinfo_mode': self.devinfo_mode,
                'items': {name: {'sha256': item['sha256'], 'bytes': item['bytes'],
                                 'partition': item['partition'],
                                 'sectors': item.get('sectors')}
                          for name, item in sorted(self.items.items())}}


def resolve_loader(directory=None, path=None, manifest=None, profile=None, route=None):
    """Locate and verify only the Firehose loader (restore needs just this one file)."""
    spec = load_manifest(manifest=_route_manifest(route, manifest))
    _check_model(spec, profile)
    entries = [(name, item) for name, item in spec['materials'].items()
               if item['partition'] is None]
    if len(entries) != 1:
        raise MaterialError('material manifest must define exactly one Firehose loader')
    name, item = entries[0]
    if path is not None:
        candidate = Path(path)
    elif directory is not None:
        candidate = Path(directory) / name
    else:
        raise MaterialError('no loader given: pass --loader or set A5_IMAGES_DIR')
    if not candidate.is_file():
        raise MaterialError('Firehose loader not found: ' + str(candidate))
    size = candidate.stat().st_size
    actual = _digest_file(candidate)
    if size != item['bytes'] or actual != item['sha256']:
        raise MaterialError('Firehose loader does not match the pinned SHA-256: ' + str(candidate))
    return candidate


def verify(directory, manifest=None, profile=None, include_userdata=False, route=None):
    """Return :class:`Materials`, or raise :class:`MaterialError` before any device I/O."""
    if directory is None:
        raise MaterialError('no material directory given: pass --images-dir or set A5_IMAGES_DIR')
    directory = Path(directory)
    if not directory.is_dir():
        raise MaterialError('material directory not found: ' + str(directory))
    spec = load_manifest(manifest=_route_manifest(route, manifest))
    _check_model(spec, profile)
    required = _required_names(include_userdata, route, spec)
    if not required.issubset(spec['materials']):
        raise MaterialError('material manifest lacks required safe-flow entries')
    missing, mismatched, items = [], [], {}
    for name, entry in spec['materials'].items():
        if entry.get('partition') == 'userdata' and not include_userdata:
            continue
        path = directory / name
        if not path.is_file():
            if name in required:
                missing.append(name)
            continue
        size = path.stat().st_size
        actual = _digest_file(path)
        if size != entry['bytes'] or actual != entry['sha256']:
            mismatched.append('%s (expected %s/%d, found %s/%d)'
                              % (name, entry['sha256'], entry['bytes'], actual, size))
            continue
        items[name] = {'path': path, 'sha256': actual, 'bytes': size,
                       'partition': entry['partition'], 'sectors': entry.get('sectors')}
    if missing or mismatched:
        parts = []
        if missing:
            parts.append('missing: ' + ', '.join(sorted(missing)))
        if mismatched:
            parts.append('sha256 mismatch: ' + '; '.join(mismatched))
        raise MaterialError('engineering materials rejected (' + ' | '.join(parts) + ')')
    return Materials(directory, spec, items)
