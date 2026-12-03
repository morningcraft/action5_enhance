"""Offline tests for foundation/prep/bridge.py (JSON CLI and API surface)."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import prep_support as support
from prep_support import (PROFILE, SECTOR, bridge, edl, images, prepare, restore,
                          usb_devices)
import abl_derive
import routes

EDL_RECORD = {'serial': support.DEVICE_SERIAL, 'cid': support.EDL_CID,
              'location': '01110000'}
ORDINARY_INVENTORY = support.make_inventory(
    'ordinary', ordinary=[{'serial': support.DEVICE_SERIAL, 'location': '01240000'}])
EDL_INVENTORY = support.make_inventory('edl', edl=[dict(EDL_RECORD)])


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-bridge-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.state_dir = self.root / 'state'
        self.path = prepare.state_path(self.state_dir)
        self.materials = support.materials_fixture(self.root / 'materials', userdata_sectors=8)
        self.manifest_path = support.copy_manifest(self.materials.manifest,
                                                   self.root / 'manifest.json')
        adb = mock.patch.object(bridge, 'adb_output', return_value='')
        adb.start()
        self.addCleanup(adb.stop)
        status = mock.patch.object(bridge.usb_state, 'status', return_value={
            'state':'absent', 'message':'offline observation', 'hints':[]})
        status.start()
        self.addCleanup(status.stop)

    def common(self, **overrides):
        values = dict(state_dir=self.state_dir,
                      images_dir_override=self.materials.directory,
                      manifest_path=self.manifest_path)
        values.update(overrides)
        return values

    def seed(self, *steps):
        state = prepare.new_state()
        serial = support.DEVICE_SERIAL
        if 'identify' in steps:
            prepare.record(self.path, state, 'identify', 'ok', {'mode': 'ordinary'}, serial=serial)
        if 'prepare' in steps:
            prepare.record(self.path, state, 'prepare', 'ok', {'session': 'prepare-x'})
        if 'verify_root' in steps:
            prepare.record(self.path, state, 'verify_root', 'ok', {'id': 'uid=0(root)'})

    def inventory(self, value):
        return mock.patch.object(bridge, '_inventory', return_value=value)


class StatusTests(BridgeCase):
    def test_status_combines_profile_progress_materials_and_sessions(self):
        self.seed('identify')
        with self.inventory(EDL_INVENTORY):
            payload = bridge.command_status(**self.common())
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['schema'], bridge.PLAYBOOK_SCHEMA)
        self.assertEqual(payload['profile']['id'], PROFILE['id'])
        self.assertEqual(sorted(payload['dependencies']), ['adb', 'edlclient', 'error', 'pyusb'])
        self.assertEqual(payload['inventory']['mode'], 'edl')
        self.assertEqual(payload['state']['serial'], support.DEVICE_SERIAL)
        self.assertEqual(payload['state']['phase'], 'edl')
        self.assertEqual(payload['state']['next'], 'prepare')
        self.assertTrue(payload['materials']['ready'])
        self.assertEqual(payload['sessions']['root'], str(self.state_dir / 'sessions'))
        self.assertFalse(payload['restore']['available'])

    def test_status_degrades_without_dependencies_or_materials(self):
        with mock.patch.object(bridge, '_inventory', return_value={
                'mode':'unavailable','ordinary':[], 'edl':[], 'error':'no pyusb'}):
            payload = bridge.command_status(state_dir=self.state_dir,
                                            images_dir_override=self.root / 'absent',
                                            manifest_path=self.manifest_path)
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['inventory']['mode'], 'unavailable')
        self.assertIn('no pyusb', payload['inventory']['error'])
        self.assertFalse(payload['materials']['ready'])
        self.assertEqual(payload['materials']['missing'],
                         sorted(images.DEFAULT_MANIFEST['materials']))

    def test_status_reports_a_recorded_prepare_session(self):
        sessions = self.state_dir / 'sessions' / 'prepare-20260101-000000'
        sessions.mkdir(parents=True)
        (sessions / 'receipt.json').write_text('{}')
        with self.inventory(EDL_INVENTORY):
            payload = bridge.command_status(**self.common())
        self.assertTrue(payload['restore']['available'])
        self.assertEqual(payload['restore']['session'], str(sessions))


class IdentifyTests(BridgeCase):
    def test_identify_records_the_single_normal_mode_serial(self):
        with self.inventory(ORDINARY_INVENTORY):
            payload = bridge.command_identify(**self.common())
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['serial'], support.DEVICE_SERIAL)
        self.assertEqual(payload['state']['phase'], 'ordinary')
        self.assertIsNone(payload['state']['next'], 'preparation needs 9008 mode')
        self.assertEqual(prepare.load(self.path)['serial'], support.DEVICE_SERIAL)

    def test_identify_requires_one_normal_mode_camera(self):
        with self.inventory(support.make_inventory('edl', edl=[dict(EDL_RECORD)])):
            with self.assertRaisesRegex(bridge.BridgeError, 'normal USB'):
                bridge.command_identify(**self.common())
        with self.inventory(support.make_inventory(
                'multiple', ordinary=[{'serial': support.DEVICE_SERIAL}, {'serial': 'DEADBEEF'}])):
            with self.assertRaisesRegex(bridge.BridgeError, 'multiple'):
                bridge.command_identify(**self.common())


class UnlockTests(BridgeCase):
    def self_built_materials(self, devinfo):
        """A pinned loader-only material set for bridge post-processing regressions."""
        folder = self.root / ('self-built-' + hashlib.sha256(devinfo).hexdigest()[:8])
        folder.mkdir(exist_ok=True)
        loader = b'L' * 4096
        (folder / 'RedMagicCommon_8Gen2_devprg').write_bytes(loader)
        manifest = copy.deepcopy(routes.SELF_BUILT_MANIFEST)
        manifest['materials']['loader'].update(sha256=hashlib.sha256(loader).hexdigest(), bytes=len(loader))
        state = prepare.load(self.path)
        state['route'] = routes.SELF_BUILT_ROUTE
        prepare.save(self.path, state)
        return folder, manifest

    @staticmethod
    def derived_abl_record(stock, candidate):
        """Offline stand-in for edl.derive_abl in bridge-only regressions."""
        return {
            'image': candidate,
            'source_slot': 'abl_a',
            'source_kind': 'session-backup',
            'source_session': 'offline-test',
            'source_sha256': abl_derive.STOCK_ABL_SHA256,
            'stock_payload_sha256': '0' * 64,
            'payload_sha256': abl_derive.DERIVED_PAYLOAD_SHA256,
            'derived_sha256': support.sha(candidate),
            'derived_bytes': len(candidate),
            'payload_bytes': abl_derive.DERIVED_PAYLOAD_BYTES,
            'compression': {'mode': 'offline-test', 'lzma_stream_size': 0, 'delta': 0},
            'auth': {'mode': 'offline-test', 'hash_updated': True,
                     'hash_entries_updated': [0], 'sha384_ph1': '0' * 96,
                     'previous_sha384_ph1': None, 'signature_valid': False,
                     'signature_note': 'offline test'},
            'patches': [
                {'index': 0, 'offset': 0, 'size': 4, 'locator': 'fixture',
                 'old_hex': '00000000', 'new_hex': '01000000', 'comment': 'fixture'},
                {'index': 1, 'offset': 4, 'size': 4, 'locator': 'fixture',
                 'old_hex': '00000000', 'new_hex': '01000000', 'comment': 'fixture'},
            ],
            'checks': {'size_1mib': True}, 'matches_reference_candidate': False,
            'spec': 'offline-test',
        }

    def test_direct_9008_serial_binds_identity_without_normal_usb(self):
        receipt = {'ok': True, 'reset_ack': True, 'mode': 'engineering-preparation'}
        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.edl, 'run_unlock', return_value=receipt):
            payload = bridge.command_unlock(**self.common(serial=support.DEVICE_SERIAL))
        self.assertTrue(payload['ok'])
        state = prepare.load(self.path)
        self.assertEqual(state['serial'], support.DEVICE_SERIAL)
        self.assertEqual(state['steps']['identify']['receipt']['mode'], 'edl')
        self.assertEqual(state['steps']['prepare']['status'], 'ok')

    def test_unlock_verifies_materials_before_opening_a_session(self):
        self.seed('identify')
        empty = self.root / 'empty'
        empty.mkdir()
        with self.inventory(EDL_INVENTORY):
            with mock.patch.object(bridge.edl, 'run_unlock') as runner:
                with self.assertRaises(images.MaterialError):
                    bridge.command_unlock(**self.common(images_dir_override=empty))
        runner.assert_not_called()

    def test_unlock_runs_one_session_and_records_it(self):
        self.seed('identify')
        receipt = {'ok': True, 'reset_ack': True, 'mode': 'engineering-preparation'}
        calls = []

        def fake_unlock(materials, output, target, profile=None, reset=True, **options):
            calls.append({'materials': materials, 'output': Path(output),
                          'target': target, 'profile': profile, 'reset': reset, **options})
            return receipt

        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock',
                                                              side_effect=fake_unlock):
            payload = bridge.command_unlock(**self.common())
        self.assertTrue(payload['ok'])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['target'].serial, support.DEVICE_SERIAL)
        self.assertEqual(calls[0]['target'].product,
                         'QUSB_BULK_CID:%s_SN:%s' % (support.EDL_CID, support.DEVICE_SERIAL))
        self.assertEqual(calls[0]['profile']['id'], PROFILE['id'])
        session = Path(payload['session'])
        self.assertEqual(session.parent, self.state_dir / 'sessions')
        self.assertTrue(session.name.startswith('prepare-'))
        state = prepare.load(self.path)
        self.assertEqual(state['steps']['prepare']['status'], 'ok')
        self.assertEqual(state['serial'], support.DEVICE_SERIAL)

    def test_unlock_records_a_failed_session(self):
        self.seed('identify')
        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.edl, 'run_unlock', side_effect=edl.EdlError('configure failed')):
            with self.assertRaisesRegex(edl.EdlError, 'configure failed'):
                bridge.command_unlock(**self.common())
        state = prepare.load(self.path)
        self.assertEqual(state['steps']['prepare']['status'], 'failed')
        self.assertIn('configure failed', state['steps']['prepare']['receipt']['error'])

    def test_unlock_refuses_a_different_camera(self):
        self.seed('identify')
        other = dict(EDL_RECORD, serial='DEADBEEF')
        with self.inventory(support.make_inventory('edl', edl=[other])):
            with self.assertRaises(usb_devices.UsbError):
                bridge.command_unlock(**self.common())

    def test_unlock_refuses_no_reset_without_write(self):
        self.seed('identify')
        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.edl, 'run_unlock', return_value={'ok': True}) as runner:
            bridge.command_unlock(**self.common(no_reset=True))
        self.assertFalse(runner.call_args.kwargs['reset'])

    def test_verified_virtual_firehose_write_survives_follow_up_status_failure(self):
        """A completed, readback-verified write must not invite a retry."""
        self.seed('identify')
        factory = self.materials.contents['abl-factory.img']
        device = support.VirtualDevice(abl_a=factory)
        real_unlock = edl.run_unlock

        def virtual_unlock(materials, output, target, profile=None, **options):
            return real_unlock(materials, output, target, profile=profile,
                               start=lambda _loader, selected: support.session_for(device, selected),
                               **options)

        with self.inventory(EDL_INVENTORY), \
                mock.patch.object(bridge.edl, 'run_unlock', side_effect=virtual_unlock), \
                mock.patch.object(bridge.prepare, 'status', side_effect=prepare.PrepError('status store unavailable')):
            payload = bridge.command_unlock(**self.common())
        self.assertTrue(payload['ok'])
        self.assertFalse(payload['complete'])
        self.assertIn('writes verified, follow-up status failed', payload['warning'])
        self.assertEqual(len(device.writes), 4)
        state = prepare.load(self.path)
        self.assertEqual(state['boot_session'], payload['session'])
        self.assertEqual(state['steps']['prepare']['status'], 'ok')
        self.assertIn('status store unavailable', state['postprocess_warning'])
        writes_before_retry = list(device.writes)
        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock') as runner:
            with self.assertRaisesRegex(bridge.BridgeError, 'already submitted'):
                bridge.command_unlock(**self.common())
        runner.assert_not_called()
        self.assertEqual(device.writes, writes_before_retry)

    def test_already_unlocked_d1_virtual_write_survives_status_failure(self):
        self.seed('identify')
        unlocked = bytearray(SECTOR)
        unlocked[:13] = b'ANDROID-BOOT!'
        unlocked[0x10] = unlocked[0x18] = 1
        folder, manifest = self.self_built_materials(bytes(unlocked))
        stock = b'S' * (SECTOR * 256)
        candidate = b'C' * (SECTOR * 256)
        device = support.VirtualDevice(devinfo=bytes(unlocked), abl_a=stock, abl_b=stock)
        real_unlock = edl.run_unlock

        def virtual_unlock(materials, output, target, profile=None, **options):
            return real_unlock(materials, output, target, profile=profile,
                               start=lambda _loader, selected: support.session_for(device, selected),
                               **options)

        def virtual_derive(stock_bytes):
            self.assertEqual(stock_bytes, stock)
            return self.derived_abl_record(stock, candidate)

        with self.inventory(EDL_INVENTORY), \
                mock.patch.object(routes, 'SELF_BUILT_MANIFEST', manifest), \
                mock.patch.object(bridge.edl, 'derive_abl', side_effect=virtual_derive), \
                mock.patch.object(bridge.edl, 'run_unlock', side_effect=virtual_unlock), \
                mock.patch.object(bridge.prepare, 'status', side_effect=prepare.PrepError('status store unavailable')):
            payload = bridge.command_unlock(**self.common(images_dir_override=folder, manifest_path=None))
        self.assertTrue(payload['ok'])
        self.assertIn('writes verified, follow-up status failed', payload['warning'])
        self.assertNotIn('devinfo.bin', [row[0] for row in device.writes])
        self.assertEqual(payload['receipt']['abl_sha256'], support.sha(candidate))
        self.assertEqual(payload['receipt']['abl_derived']['payload_sha256'],
                         abl_derive.DERIVED_PAYLOAD_SHA256)
        self.assertEqual(prepare.load(self.path)['steps']['prepare']['status'], 'ok')

    def test_userdata_post_write_fallback_requires_its_verified_receipt_entry(self):
        self.seed('identify')
        device = support.VirtualDevice()
        real_unlock = edl.run_unlock

        def virtual_unlock(materials, output, target, profile=None, **options):
            return real_unlock(materials, output, target, profile=profile,
                               start=lambda _loader, selected: support.session_for(device, selected),
                               **options)

        with self.inventory(EDL_INVENTORY), \
                mock.patch.object(bridge.edl, 'run_unlock', side_effect=virtual_unlock), \
                mock.patch.object(bridge.prepare, 'status', side_effect=prepare.PrepError('status store unavailable')):
            payload = bridge.command_unlock(**self.common(include_userdata=True,
                                                          confirm_userdata=support.DEVICE_SERIAL))
        self.assertTrue(payload['ok'])
        self.assertTrue(payload['receipt']['writes']['userdata']['verified'])
        receipt = dict(payload['receipt'])
        receipt['writes'] = dict(receipt['writes'])
        receipt['writes'].pop('userdata')
        self.assertFalse(bridge._verified_unlock_receipt(
            receipt, support.DEVICE_SERIAL,
            hashlib.sha256(self.materials.contents['abl-factory.img']).hexdigest(),
            hashlib.sha256(self.materials.contents['devinfo_unlocked.bin']).hexdigest(),
            hashlib.sha256(self.materials.contents['userdata.img']).hexdigest()))

    def test_post_write_failure_without_readbacks_is_not_reported_as_success(self):
        self.seed('identify')
        with self.inventory(EDL_INVENTORY), \
                mock.patch.object(bridge.edl, 'run_unlock', return_value={'ok': True}), \
                mock.patch.object(bridge.prepare, 'status', side_effect=prepare.PrepError('status store unavailable')):
            with self.assertRaisesRegex(prepare.PrepError, 'status store unavailable'):
                bridge.command_unlock(**self.common())
        self.assertEqual(prepare.load(self.path)['steps']['prepare']['status'], 'ok')

    def test_verified_virtual_firehose_write_survives_save_boot_failure(self):
        self.seed('identify')
        device = support.VirtualDevice()
        real_unlock = edl.run_unlock

        def virtual_unlock(materials, output, target, profile=None, **options):
            return real_unlock(materials, output, target, profile=profile,
                               start=lambda _loader, selected: support.session_for(device, selected),
                               **options)

        with self.inventory(EDL_INVENTORY), \
                mock.patch.object(bridge.edl, 'run_unlock', side_effect=virtual_unlock), \
                mock.patch.object(bridge, 'save_boot', side_effect=OSError('receipt follow-up unavailable')):
            payload = bridge.command_unlock(**self.common())
        self.assertTrue(payload['ok'])
        self.assertFalse(payload['complete'])
        self.assertIn('receipt follow-up unavailable', payload['warning'])
        self.assertEqual(len(device.writes), 5)
        state = prepare.load(self.path)
        self.assertEqual(state['boot_session'], payload['session'])
        self.assertEqual(state['steps']['prepare']['status'], 'ok')
        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock') as runner:
            with self.assertRaisesRegex(bridge.BridgeError, 'already submitted'):
                bridge.command_unlock(**self.common())
        runner.assert_not_called()


class InstallTests(BridgeCase):
    def receipt_file(self, payload):
        path = self.root / 'installer.json'
        path.write_text(json.dumps(payload))
        return path

    def test_install_requires_prepare_progress_and_a_receipt(self):
        with self.assertRaisesRegex(bridge.BridgeError, 'prepare the camera'):
            bridge.command_install(**self.common(), receipt_path=self.receipt_file({'ok': True}))
        self.seed('identify', 'prepare')
        with self.assertRaisesRegex(bridge.BridgeError, 'receipt'):
            bridge.command_install(**self.common())
        with self.assertRaisesRegex(bridge.BridgeError, 'valid JSON'):
            broken = self.root / 'broken.json'
            broken.write_text('{not json')
            bridge.command_install(**self.common(), receipt_path=broken)

    def test_install_records_root_and_external_receipt(self):
        self.seed('identify', 'prepare')
        root = {'id': 'uid=0(root)', 'transport': '1', 'usb': '1', 'serial': support.DEVICE_SERIAL}
        with mock.patch.object(bridge, 'verify_root', return_value=root):
            payload = bridge.command_install(
                **self.common(),
                receipt_json=json.dumps({'version': 'rc.26', 'packages': ['a5CLI']}))
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['install']['version'], 'rc.26')
        state = prepare.load(self.path)
        self.assertEqual(state['steps']['verify_root']['status'], 'ok')
        self.assertEqual(state['steps']['install']['status'], 'ok')

    def test_install_without_root_adb_is_refused(self):
        self.seed('identify', 'prepare')
        with self.assertRaisesRegex(bridge.BridgeError, 'Root ADB'):
            bridge.command_install(**self.common(),
                                   receipt_json=json.dumps({'ok': True}))


class RestoreTests(BridgeCase):
    def setUp(self):
        super().setUp()
        self.factory = b'F' * (SECTOR * 256)
        self.prepare_session = support.build_prep_session(
            self.state_dir / 'sessions' / 'prepare-20260101-000000',
            userdata_sectors=8, factory_sha=support.sha(self.factory))
        self.target = support.make_target()

    def test_restore_without_a_session_is_refused(self):
        empty = self.root / 'empty-state'
        with self.assertRaisesRegex(bridge.BridgeError, 'no preparation session'):
            bridge.command_restore(state_dir=empty, images_dir_override=self.materials.directory,
                                   manifest_path=self.manifest_path)
        self.assertFalse((empty / 'sessions').exists())

    def test_restore_dry_run_prints_the_plan_and_writes_nothing(self):
        payload = bridge.command_restore(**self.common())
        self.assertTrue(payload['ok'])
        self.assertEqual(sorted(payload['plan']['entries']),
                         ['abl_a', 'abl_b', 'devinfo'])
        self.assertIn('nothing has been changed', payload['note'])
        self.assertEqual([path.name for path in
                          (self.state_dir / 'sessions').iterdir()],
                         ['prepare-20260101-000000'])

    def test_stock_restore_requires_an_original_manifest_for_engineering_session(self):
        engineering = support.build_prep_session(
            self.state_dir / 'sessions' / 'prepare-20260102-000000',
            userdata_sectors=8, abl_a=self.factory, factory_sha=support.sha(self.factory))
        with self.assertRaisesRegex(restore.RestoreError, 'original|manifest|stock'):
            bridge.command_restore(**self.common(session=engineering.root, mode='stock'))

    def test_restore_writes_in_one_session_and_resets_progress(self):
        self.seed('identify', 'prepare', 'verify_root', 'install')
        recorded = {}

        def fake_restore(plan, output, target, loader, reset=True, include_userdata=False):
            recorded.update(plan=plan, output=Path(output), target=target,
                            loader=Path(loader), reset=reset,
                            include_userdata=include_userdata)
            return {'ok': True, 'mode': 'stock-restore'}

        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.restore, 'run_restore', side_effect=fake_restore):
            plan = bridge.command_restore(**self.common())['plan']
            payload = bridge.command_restore(**self.common(yes=True, plan_sha256=plan['plan_sha256']))
        self.assertTrue(payload['ok'])
        self.assertEqual(recorded['target'].serial, support.DEVICE_SERIAL)
        self.assertEqual(recorded['loader'].name, 'prog_ufs_firehose_sm8550.elf')
        self.assertTrue(recorded['output'].name.startswith('restore-'))
        self.assertTrue(recorded['output'].parent == self.state_dir / 'sessions')
        self.assertFalse(recorded['include_userdata'])
        self.assertEqual(prepare.load(self.path)['steps'], {})
        retry_plan = bridge.command_restore(**self.common())['plan']
        with self.assertRaisesRegex(bridge.BridgeError, 'do not repeat'):
            bridge.command_restore(**self.common(yes=True, plan_sha256=retry_plan['plan_sha256']))

    def test_restore_can_skip_userdata(self):
        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.restore, 'run_restore', return_value={'ok': True}) as runner:
            plan = bridge.command_restore(**self.common())['plan']
            bridge.command_restore(**self.common(yes=True, include_userdata=False, plan_sha256=plan['plan_sha256']))
        self.assertFalse(runner.call_args.kwargs['include_userdata'])

    def test_verified_virtual_restore_survives_follow_up_status_failure(self):
        device = support.VirtualDevice()
        real_restore = restore.run_restore

        def virtual_restore(plan, output, target, loader, **options):
            return real_restore(plan, output, target, loader,
                                start=lambda _loader, selected: support.session_for(device, selected),
                                **options)

        plan = bridge.command_restore(**self.common())['plan']
        with self.inventory(EDL_INVENTORY), \
                mock.patch.object(bridge.restore, 'run_restore', side_effect=virtual_restore), \
                mock.patch.object(bridge.prepare, 'status', side_effect=prepare.PrepError('status store unavailable')):
            payload = bridge.command_restore(**self.common(yes=True, plan_sha256=plan['plan_sha256']))
        self.assertTrue(payload['ok'])
        self.assertFalse(payload['complete'])
        self.assertIn('writes verified, follow-up status failed', payload['warning'])
        state = prepare.load(self.path)
        self.assertEqual(state['boot_session'], payload['session'])
        self.assertEqual(state['postprocess_operation'], 'restore')
        writes_before_retry = list(device.writes)
        retry_plan = bridge.command_restore(**self.common())['plan']
        with self.assertRaisesRegex(bridge.BridgeError, 'do not repeat'):
            bridge.command_restore(**self.common(yes=True, plan_sha256=retry_plan['plan_sha256']))
        self.assertEqual(device.writes, writes_before_retry)


class SessionDirectoryTests(BridgeCase):
    def test_latest_session_prefers_the_newest_prepare_session(self):
        root = self.state_dir / 'sessions'
        for name in ('prepare-20260101-000000', 'prepare-20260102-000000',
                     'restore-20260103-000000'):
            (root / name).mkdir(parents=True)
        self.assertEqual(bridge.latest_session(root).name, 'prepare-20260102-000000')
        self.assertIsNone(bridge.latest_session(self.root / 'absent'))

    def test_unique_session_never_collides(self):
        root = self.state_dir / 'sessions'
        with mock.patch.object(bridge.time, 'strftime', return_value='20260101-000000'):
            first = bridge.unique_session(root, 'prepare')
            first.mkdir(parents=True)
            second = bridge.unique_session(root, 'prepare')
        self.assertEqual(first.name, 'prepare-20260101-000000')
        self.assertEqual(second.name, 'prepare-20260101-000000-1')


class ResetTests(BridgeCase):
    def test_reset_clears_progress_and_keeps_an_archive(self):
        self.seed('identify')
        payload = bridge.command_reset(**self.common())
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['state']['completed'], [])
        self.assertEqual(prepare.load(self.path)['steps'], {})
        self.assertTrue((self.state_dir / 'state-history').is_dir())


class CliTests(BridgeCase):
    def run_cli(self, *arguments, env=None):
        environment = dict(os.environ, PATH='/nonexistent')
        for name in list(environment):
            if name.startswith('A5_'):
                environment.pop(name)
        if env:
            environment.update(env)
        return subprocess.run([sys.executable, '-B', str(bridge.__file__), *arguments],
                              capture_output=True, text=True, env=environment, timeout=120)

    def test_cli_status_emits_one_json_object_without_dependencies(self):
        result = self.run_cli('status', '--state-dir', str(self.state_dir),
                              '--images-dir', str(self.materials.directory),
                              '--manifest', str(self.manifest_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0])
        self.assertTrue(payload['ok'])
        self.assertFalse(payload['dependencies']['pyusb'])
        self.assertFalse(payload['dependencies']['adb'])
        self.assertTrue(payload['materials']['ready'])

    def test_cli_errors_are_json_with_exit_code_one(self):
        result = self.run_cli('unlock', '--state-dir', str(self.state_dir),
                              '--images-dir', str(self.materials.directory),
                              '--manifest', str(self.manifest_path))
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertFalse(payload['ok'])
        self.assertIn('9008', payload['error'])

    def test_cli_reset_and_restore_errors_are_json(self):
        reset = self.run_cli('reset', '--state-dir', str(self.state_dir))
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertTrue(json.loads(reset.stdout)['ok'])
        restore_result = self.run_cli('restore', '--state-dir', str(self.state_dir))
        self.assertEqual(restore_result.returncode, 1)
        self.assertIn('no preparation session', json.loads(restore_result.stdout)['error'])


class SafetyFlowTests(BridgeCase):
    def test_default_unlock_passes_explicit_skip_and_pending_is_not_complete(self):
        self.seed('identify')
        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock',
                return_value={'ok': True, 'reset_ack': True}) as runner:
            result = bridge.command_unlock(**self.common())
        self.assertFalse(runner.call_args.kwargs['include_userdata'])
        self.assertFalse(result['complete'])
        self.assertEqual(result['boot_verification']['status'], 'pending')
        state = prepare.load(self.path)
        self.assertEqual(state['boot_session'], result['session'])
        self.assertNotIn('verify_root', state['steps'])

    def test_include_userdata_requires_second_confirmation_even_when_guard_unknown(self):
        self.seed('identify')
        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock') as runner:
            with self.assertRaisesRegex(bridge.BridgeError, 'second'):
                bridge.command_unlock(**self.common(include_userdata=True))
        runner.assert_not_called()
        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock',
                return_value={'ok': True}) as runner:
            bridge.command_unlock(**self.common(include_userdata=True,
                                                 confirm_userdata=support.DEVICE_SERIAL))
        self.assertTrue(runner.call_args.kwargs['include_userdata'])

    def test_write_success_cannot_be_submitted_again_or_installed_before_boot_check(self):
        self.seed('identify', 'prepare')
        with mock.patch.object(bridge.edl, 'run_unlock') as runner:
            with self.assertRaisesRegex(bridge.BridgeError, 'already submitted'):
                bridge.command_unlock(**self.common())
        runner.assert_not_called()
        state = prepare.load(self.path)
        state['boot_verification'] = {'status': 'pending'}
        prepare.save(self.path, state)
        with self.assertRaisesRegex(bridge.BridgeError, 'verify camera startup'):
            bridge.command_install(**self.common(), receipt_json='{"ok":true}')

    def test_boot_failure_is_recorded_and_retry_only_observes(self):
        self.seed('identify', 'prepare')
        state = prepare.load(self.path)
        state['boot_session'] = str(self.root / 'session')
        prepare.save(self.path, state)
        with mock.patch.object(bridge.boot, 'verify', return_value={'status':'needs_replug'}), \
                mock.patch.object(bridge.edl, 'run_unlock') as writer:
            result = bridge.command_verify_boot(**self.common(timeout=0))
        writer.assert_not_called()
        self.assertTrue(result['ok'])
        self.assertFalse(result['complete'])
        self.assertEqual(prepare.load(self.path)['boot_verification']['status'], 'needs_replug')
        self.assertNotIn('verify_root', prepare.load(self.path)['steps'])

    def test_boot_success_marks_root_but_failed_repair_does_not(self):
        self.seed('identify', 'prepare')
        state = prepare.load(self.path)
        state['boot_session'] = str(self.root / 'session')
        prepare.save(self.path, state)
        with mock.patch.object(bridge.boot, 'repair', return_value={'status':'failed'}):
            result = bridge.command_repair(**self.common(confirm_serial=support.DEVICE_SERIAL))
        self.assertFalse(result['complete'])
        self.assertNotIn('verify_root', prepare.load(self.path)['steps'])
        with mock.patch.object(bridge.boot, 'verify', return_value={'status':'ok'}):
            result = bridge.command_verify_boot(**self.common(timeout=0))
        self.assertTrue(result['complete'])
        self.assertEqual(prepare.load(self.path)['steps']['verify_root']['status'], 'ok')

    def test_cli_defaults_and_explicit_include_are_forwarded(self):
        for flags, expected in [((), False), (('--skip-userdata',), False),
                                (('--include-userdata','--confirm-userdata',support.DEVICE_SERIAL),True)]:
            with mock.patch.object(bridge, 'ensure_runtime'), \
                    mock.patch.object(bridge, 'command_unlock', return_value={'ok':True}) as call, \
                    mock.patch('builtins.print'):
                self.assertEqual(bridge.main(['unlock', *flags]), 0)
            self.assertEqual(call.call_args.kwargs['include_userdata'], expected)

    def test_readonly_status_does_not_overwrite_concurrent_prepare_state(self):
        self.seed('identify')
        before = self.path.read_bytes()
        with self.inventory(ORDINARY_INVENTORY):
            payload = bridge.command_status(**self.common())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn('extensions_installed', payload)
        self.assertIn('data_guard', payload)


class RestoreConfirmationTests(RestoreTests):
    def test_restore_needs_the_current_plan_digest_before_opening_usb(self):
        with mock.patch.object(bridge.usb, 'discover_with_location') as inventory:
            with self.assertRaisesRegex(bridge.BridgeError, 'plan'):
                bridge.command_restore(**self.common(yes=True))
            with self.assertRaisesRegex(bridge.BridgeError, 'plan'):
                bridge.command_restore(**self.common(yes=True, plan_sha256='0'*64))
        inventory.assert_not_called()


class HostLockTests(BridgeCase):
    def test_identify_and_install_cannot_overwrite_a_locked_preparation(self):
        self.seed('identify', 'prepare')
        before = self.path.read_bytes()
        with bridge.mutation(self.state_dir), mock.patch.object(bridge.usb, 'discover_with_location') as discover:
            for call in (bridge.command_identify, bridge.command_install):
                with self.assertRaisesRegex(bridge.BridgeError, 'in progress'):
                    call(**self.common())
        self.assertEqual(self.path.read_bytes(), before)
        discover.assert_not_called()

    def test_identify_caches_the_root_observed_extension_guard(self):
        snapshot = {'boot_id': 'same-boot', 'base_exists': True, 'ledger_exists': True,
                    'files': {bridge.boot.DROPINS[0]: {'references_launch': True}}}
        with self.inventory(ORDINARY_INVENTORY), \
                mock.patch.object(bridge.boot, 'select_target', return_value={'transport':'7'}), \
                mock.patch.object(bridge.boot, 'inspect', return_value=snapshot):
            bridge.command_identify(**self.common())
        guard = prepare.load(self.path)['data_guard']
        self.assertTrue(guard['extensions_installed'])
        self.assertEqual(guard['dropins'], [bridge.boot.DROPINS[0]])


if __name__ == '__main__':
    unittest.main()
