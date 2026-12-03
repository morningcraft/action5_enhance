"""Explicit offline preparation bridge using a persistent virtual Firehose.

This file is selected only by Workbench --fixture --prep-fixture. It never
calls physical USB discovery, a hardware session, or the ADB executable.
"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from contextlib import nullcontext
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prep_support as support
import abl_derive
import bridge
import boot
import routes
import usb_state

SERIAL = 'A1B2C3D4'
# The offline bridge never reads a real camera dump.  It therefore substitutes
# synthetic stock/candidate bytes and an equally synthetic derivation result;
# the physical session always uses abl_derive.derive_abl().
DEMO_STOCK = b'S' * (support.SECTOR * 256)
DEMO_CANDIDATE = b'C' * (support.SECTOR * 256)


def demo_derive(stock):
    """Offline stand-in for the self-built route's stock->candidate derivation."""
    if stock != DEMO_STOCK:
        raise abl_derive.AblDeriveError('ABL 不是本路线支持的 stock 基线')
    return {
        'image': DEMO_CANDIDATE,
        'source_sha256': support.sha(stock),
        'stock_payload_sha256': '0' * 64,
        'payload_sha256': abl_derive.DERIVED_PAYLOAD_SHA256,
        'derived_sha256': support.sha(DEMO_CANDIDATE),
        'derived_bytes': len(DEMO_CANDIDATE),
        'payload_bytes': abl_derive.DERIVED_PAYLOAD_BYTES,
        'compression': {'mode': 'offline-fixture', 'lzma_stream_size': 0, 'delta': 0},
        'auth': {'mode': 'offline-fixture', 'hash_updated': True,
                 'hash_entries_updated': [0], 'sha384_ph1': '0' * 96,
                 'previous_sha384_ph1': None, 'signature_valid': False,
                 'signature_note': 'offline fixture: no vendor signature involved'},
        'patches': [
            {'index': 0, 'offset': 0, 'size': 4, 'locator': 'fixture',
             'old_hex': '00000000', 'new_hex': '01000000', 'comment': 'fixture'},
            {'index': 1, 'offset': 4, 'size': 4, 'locator': 'fixture',
             'old_hex': '00000000', 'new_hex': '01000000', 'comment': 'fixture'},
        ],
        'checks': {'size_1mib': True}, 'matches_reference_candidate': False,
        'spec': 'offline-fixture',
    }


def run(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('action')
    parser.add_argument('--state-dir', required=True, type=Path)
    parser.add_argument('--images-dir')
    args, _ = parser.parse_known_args(argv)
    scenario = os.environ.get('A5_PREP_FIXTURE_SCENARIO', 'success')
    if args.action == 'status' and scenario == 'stdout-empty':
        return 0
    if args.action == 'status' and scenario == 'stdout-nonzero':
        print(json.dumps({'ok': True, 'note': 'fixture nonzero exit'}))
        return 9
    state = args.state_dir
    state.mkdir(parents=True, exist_ok=True)
    simulation_path = state / 'simulation.json'
    simulation = (json.loads(simulation_path.read_text()) if simulation_path.is_file()
                  else {'phase': 'qdl' if scenario == 'qdl-900e' else 'ordinary',
                        'unlock_calls': 0, 'restore_calls': 0, 'writes': 0})
    material = support.materials_fixture(state / 'materials')
    manifest = support.copy_manifest(material.manifest, state / 'manifest.json')
    # Synthetic replacements exist only inside this explicit offline bridge.
    # Self-built route: only the loader is a material; the ABL candidate is
    # derived from the session's own stock backup.
    route_manifest = deepcopy(routes.SELF_BUILT_MANIFEST)
    for role, data in [('loader', b'R' * 4096)]:
        entry = route_manifest['materials'][role]
        (material.directory / entry['file']).write_bytes(data)
        entry.update(sha256=support.sha(data), bytes=len(data))
    disk = state / 'virtual-disk'
    disk.mkdir(exist_ok=True)
    raw = {name: (disk / name).read_bytes() if (disk / name).exists() else None
           for name in ('devinfo', 'abl_a', 'abl_b', 'userdata')}
    original_devinfo = bytearray(b'V' * support.SECTOR)
    original_devinfo[:13] = b'ANDROID-BOOT!'
    original_devinfo[0x10] = original_devinfo[0x18] = 0
    device = support.VirtualDevice(abl_a=raw['abl_a'] or DEMO_STOCK,
                                   abl_b=raw['abl_b'] or DEMO_STOCK,
                                   devinfo=raw['devinfo'] or bytes(original_devinfo),
                                   userdata=raw['userdata'])
    target = support.make_target(serial=SERIAL)

    def inventory(*_args, **_kwargs):
        mode = simulation['phase']
        if mode == 'edl':
            return support.make_inventory('edl', edl=[{'serial': SERIAL, 'cid': '0437'}])
        if mode == 'qdl':
            return {'mode':'qdl','ordinary':[], 'edl':[], 'qdl':[{'serial':SERIAL,'cid':'0437'}]}
        if mode == 'missing':
            return support.make_inventory('none')
        return support.make_inventory('ordinary', ordinary=[{'serial': SERIAL}])

    def adb_output(*_args, **_kwargs):
        if simulation['phase'] != 'booted' or scenario == 'normal-no-adb':
            return ''
        return ('List of devices attached\n' + SERIAL + ' device usb:1 '
                'product:qcs8550_ac204 transport_id:1\n')

    def snapshot():
        broken = scenario == 'repair' and not simulation.get('repaired')
        files = {path: {'regular': True, 'references_launch': True, 'sha256': 'a' * 64}
                 for path in boot.DROPINS} if broken else {}
        return {'cmdline': 'mp_state=production androidboot.secure_debug=0' if scenario == 'bad-cmdline' else 'mp_state=engineering androidboot.secure_debug=1 androidboot.access_control=1',
                'uid': 0, 'boot_id': 'offline-boot', 'base_exists': not broken,
                'ledger_exists': not broken, 'launch_exists': not broken, 'files': files,
                'services': {name: {'ActiveState': 'failed' if broken or scenario == 'failed' else 'active',
                                   'SubState': 'failed' if broken or scenario == 'failed' else 'running',
                                   'MainPID': '0' if broken or scenario == 'failed' else str(100 + i)}
                             for i, name in enumerate(boot.SERVICES)}}

    def shell(_target, command, **_kwargs):
        if command == 'id':
            return 'uid=2000(shell)' if scenario == 'not-root' else 'uid=0(root) gid=0(root)'
        if 'def save_json(' in _kwargs.get('input_text', ''):
            simulation['repaired'] = True
            return json.dumps({'backup': '/offline/repair', 'disabled': list(boot.DROPINS),
                               'root_readonly_restored': True})
        return json.dumps(snapshot())

    def start(_loader, selected):
        if scenario == 'protocol-noise':
            print('fixture dependency stdout noise')
            os.write(1, b'fixture native stdout noise\n')
        if scenario == 'write-failed':
            device.fail_on = 'devinfo_unlocked'
        return support.session_for(device, selected)

    # Replace user path arguments with generated test-only materials; paths from
    # an HTTP request cannot turn this fixture into a physical bridge.
    def remove_option(name):
        nonlocal argv
        if name in argv:
            i = argv.index(name)
            del argv[i:i + 2]
    remove_option('--images-dir')
    argv += ['--images-dir', str(material.directory)]
    selected = bridge.prepare.load(bridge.prepare.state_path(state)).get('route', routes.LEGACY_ROUTE)
    if selected == routes.LEGACY_ROUTE:
        argv += ['--manifest', str(manifest)]
    if args.action == 'verify-boot':
        simulation['phase'] = ('missing' if scenario == 'needs_replug' else
                               'qdl' if scenario == 'qdl-900e' else 'booted')
        remove_option('--timeout')
        argv += ['--timeout', '0']
    if args.action == 'restore' and '--original-manifest' in argv:
        remove_option('--original-manifest')
        sources = {}
        for name, data in [('devinfo', bytes(support.SECTOR)),
                           ('abl_a', b'A' * support.SECTOR * 256),
                           ('abl_b', b'B' * support.SECTOR * 256)]:
            item = state / ('stock-' + name)
            item.write_bytes(data)
            sources[name] = {'source': str(item), 'sha256': support.sha(data)}
        original = state / 'original-manifest.json'
        original.write_text(json.dumps({'schema': 1, 'kind': 'stock-backup',
                                        'serial': SERIAL, 'sources': sources}))
        argv += ['--original-manifest', str(original)]
    if args.action == 'restore':
        simulation['phase'] = 'edl'
    if args.action == 'unlock':
        simulation['unlock_calls'] += 1
    if args.action == 'restore' and '--yes' in argv:
        simulation['restore_calls'] += 1
    pure_usb_status = usb_state.status
    def observe_usb(**kwargs):
        kwargs.update(inventory=inventory(), adb_text=adb_output(), fastboot_text='', auth_log='')
        return pure_usb_status(**kwargs)

    status_fault = (mock.patch.object(bridge.prepare, 'status', side_effect=RuntimeError('fixture post status failed'))
                    if scenario == 'post-status-failed' and args.action == 'unlock' else nullcontext())
    with status_fault, mock.patch.object(bridge, 'ensure_runtime'), \
            mock.patch.object(bridge, 'dependencies', return_value={'pyusb': True, 'edlclient': True, 'adb': True}), \
            mock.patch.object(routes, 'SELF_BUILT_MANIFEST', route_manifest), \
            mock.patch.object(bridge.usb_state, 'status', side_effect=observe_usb), \
            mock.patch.object(bridge, '_inventory', side_effect=inventory), \
            mock.patch.object(bridge.usb, 'discover_with_location', side_effect=inventory), \
            mock.patch.object(bridge, 'adb_output', side_effect=adb_output), \
            mock.patch.object(bridge, 'adb_shell', side_effect=shell), \
            mock.patch.object(bridge.edl, 'start_session', side_effect=start), \
            mock.patch.object(bridge.edl, 'derive_abl', side_effect=demo_derive):
        result = bridge.main(argv)
    if args.action == 'identify' and result == 0:
        simulation['phase'] = 'edl'
    if args.action in ('unlock', 'restore') and result == 0:
        simulation['phase'] = 'edl'
    simulation['writes'] += len(device.writes)
    simulation['userdata_writes'] = simulation.get('userdata_writes', 0) + sum(
        row[1] == 0 and row[2] == support.USERDATA_FIRST for row in device.writes)
    simulation_path.write_text(json.dumps(simulation, sort_keys=True))
    for name, data in [('devinfo', device.partitions[(4, support.DEVINFO_FIRST)]),
                       ('abl_a', device.partitions[(4, support.ABL_A_FIRST)]),
                       ('abl_b', device.partitions[(4, support.ABL_B_FIRST)]),
                       ('userdata', device.userdata)]:
        (disk / name).write_bytes(data)
    return result


if __name__ == '__main__':
    raise SystemExit(run())
