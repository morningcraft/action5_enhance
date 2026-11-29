"""Explicit offline preparation bridge using a persistent virtual Firehose.

This file is selected only by Workbench --fixture --prep-fixture. It never
calls physical USB discovery, a hardware session, or the ADB executable.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prep_support as support
import bridge
import boot

SERIAL = 'A1B2C3D4'


def run(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('action')
    parser.add_argument('--state-dir', required=True, type=Path)
    parser.add_argument('--images-dir')
    args, _ = parser.parse_known_args(argv)
    state = args.state_dir
    state.mkdir(parents=True, exist_ok=True)
    simulation_path = state / 'simulation.json'
    simulation = (json.loads(simulation_path.read_text()) if simulation_path.is_file()
                  else {'phase': 'ordinary', 'unlock_calls': 0, 'restore_calls': 0, 'writes': 0})
    material = support.materials_fixture(state / 'materials')
    manifest = support.copy_manifest(material.manifest, state / 'manifest.json')
    disk = state / 'virtual-disk'
    disk.mkdir(exist_ok=True)
    raw = {name: (disk / name).read_bytes() if (disk / name).exists() else None
           for name in ('devinfo', 'abl_a', 'abl_b', 'userdata')}
    device = support.VirtualDevice(abl_a=raw['abl_a'] or material.contents['abl-factory.img'],
                                   abl_b=raw['abl_b'], devinfo=raw['devinfo'], userdata=raw['userdata'])
    scenario = os.environ.get('A5_PREP_FIXTURE_SCENARIO', 'success')
    target = support.make_target(serial=SERIAL)

    def inventory(*_args, **_kwargs):
        mode = simulation['phase']
        if mode == 'edl':
            return support.make_inventory('edl', edl=[{'serial': SERIAL, 'cid': '0437'}])
        if mode == 'missing':
            return support.make_inventory('none')
        return support.make_inventory('ordinary', ordinary=[{'serial': SERIAL}])

    def adb_output(*_args, **_kwargs):
        if simulation['phase'] != 'booted':
            return ''
        return ('List of devices attached\n' + SERIAL + ' device usb:1 '
                'product:qcs8550_ac204 transport_id:1\n')

    def snapshot():
        broken = scenario == 'repair' and not simulation.get('repaired')
        files = {path: {'regular': True, 'references_launch': True, 'sha256': 'a' * 64}
                 for path in boot.DROPINS} if broken else {}
        return {'uid': 0, 'boot_id': 'offline-boot', 'base_exists': not broken,
                'ledger_exists': not broken, 'launch_exists': not broken, 'files': files,
                'services': {name: {'ActiveState': 'failed' if broken or scenario == 'failed' else 'active',
                                   'SubState': 'failed' if broken or scenario == 'failed' else 'running',
                                   'MainPID': '0' if broken or scenario == 'failed' else str(100 + i)}
                             for i, name in enumerate(boot.SERVICES)}}

    def shell(_target, command, **_kwargs):
        if command == 'id':
            return 'uid=0(root) gid=0(root)'
        if 'def save_json(' in _kwargs.get('input_text', ''):
            simulation['repaired'] = True
            return json.dumps({'backup': '/offline/repair', 'disabled': list(boot.DROPINS),
                               'root_readonly_restored': True})
        return json.dumps(snapshot())

    def start(_loader, selected):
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
    argv += ['--images-dir', str(material.directory), '--manifest', str(manifest)]
    if args.action == 'verify-boot':
        simulation['phase'] = 'missing' if scenario == 'needs_replug' else 'booted'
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
    with mock.patch.object(bridge, 'ensure_runtime'), \
            mock.patch.object(bridge, 'dependencies', return_value={'pyusb': True, 'edlclient': True, 'adb': True}), \
            mock.patch.object(bridge, '_inventory', side_effect=inventory), \
            mock.patch.object(bridge.usb, 'discover_with_location', side_effect=inventory), \
            mock.patch.object(bridge, 'adb_output', side_effect=adb_output), \
            mock.patch.object(bridge, 'adb_shell', side_effect=shell), \
            mock.patch.object(bridge.edl, 'start_session', side_effect=start):
        result = bridge.main(argv)
    if args.action == 'identify' and result == 0:
        simulation['phase'] = 'edl'
    if args.action in ('unlock', 'restore') and result == 0:
        simulation['phase'] = 'edl'
    simulation['writes'] += len(device.writes)
    simulation_path.write_text(json.dumps(simulation, sort_keys=True))
    for name, data in [('devinfo', device.partitions[(4, support.DEVINFO_FIRST)]),
                       ('abl_a', device.partitions[(4, support.ABL_A_FIRST)]),
                       ('abl_b', device.partitions[(4, support.ABL_B_FIRST)]),
                       ('userdata', device.userdata)]:
        (disk / name).write_bytes(data)
    return result


if __name__ == '__main__':
    raise SystemExit(run())
