"""Fixed, reviewed preparation routes.

Routes are identifiers, not file paths.  In particular, callers cannot supply
an arbitrary manifest to turn the self-built route into different bytes.

The self-built route no longer ships or asks for a candidate ABL file: after the
EDL session has twice-read ``abl_a``, the candidate is derived on this machine
from that verified stock baseline (see ``abl_derive.py``).  The only user
material left on the self-built route is the Firehose loader.
"""
from copy import deepcopy

LEGACY_ROUTE = 'legacy-engineering'
SELF_BUILT_ROUTE = 'self-built-engineering-2026-12-01'

# This deliberately uses logical roles.  ``manifest_for_route`` compiles it to
# the schema-1 filename keyed shape consumed by the existing material verifier.
SELF_BUILT_MANIFEST = {
    'schema': 1, 'route': SELF_BUILT_ROUTE,
    'model': 'qcs8550_ac204', 'baseline': 'ac204-b4deabe-5.15.123-ab602',
    'devinfo': {'mode': 'minimal-unlock', 'bytes': 4096, 'sectors': 1,
                'patch': {'0x10': 1, '0x18': 1}},
    'materials': {
        'loader': {'file': 'RedMagicCommon_8Gen2_devprg',
                   'sha256': 'b85fb0e651f88f12e3c9b7b56c0f7229449c410f87fc20c6bc35698516383297',
                   'bytes': 1768340, 'partition': None},
    },
}

_INFO = {
    LEGACY_ROUTE: {'id': LEGACY_ROUTE, 'label': '旧工程路线',
                   'requires_cmdline': False, 'devinfo_mode': 'pending-contract',
                   'allows_userdata': True},
    SELF_BUILT_ROUTE: {'id': SELF_BUILT_ROUTE, 'label': '自研工程路线（2026-12-01）',
                       'requires_cmdline': True, 'devinfo_mode': 'minimal-unlock',
                       'allows_userdata': False},
}


def route_info(route_id):
    try:
        return dict(_INFO[route_id])
    except KeyError as error:
        raise ValueError('unknown preparation route: ' + str(route_id)) from error


def list_routes():
    return [route_info(route_id) for route_id in (LEGACY_ROUTE, SELF_BUILT_ROUTE)]


def manifest_for_route(route_id):
    """Return the existing schema-1 material manifest for a fixed route."""
    route_info(route_id)
    if route_id == LEGACY_ROUTE:
        return None
    source = deepcopy(SELF_BUILT_MANIFEST)
    compiled = {name: dict(entry) for name, entry in source['materials'].items()}
    materials = {}
    for logical, entry in compiled.items():
        name = entry.pop('file')
        materials[name] = entry
    source['materials'] = materials
    return source
