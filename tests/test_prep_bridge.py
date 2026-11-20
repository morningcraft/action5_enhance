"""Offline tests for foundation/prep/bridge.py (JSON CLI and API surface)."""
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
        return mock.patch.object(bridge.usb, 'discover_with_location', return_value=value)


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
        with mock.patch.object(bridge.usb, 'discover_with_location',
                               side_effect=usb_devices.UsbDependencyError('no pyusb')):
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
    def test_unlock_requires_a_recorded_identify(self):
        with self.inventory(EDL_INVENTORY):
            with self.assertRaisesRegex(bridge.BridgeError, 'identify'):
                bridge.command_unlock(**self.common())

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

        def fake_unlock(materials, output, target, profile=None, reset=True):
            calls.append({'materials': materials, 'output': Path(output),
                          'target': target, 'profile': profile, 'reset': reset})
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
                         ['abl_a', 'abl_b', 'devinfo', 'userdata'])
        self.assertIn('nothing has been changed', payload['note'])
        self.assertEqual([path.name for path in
                          (self.state_dir / 'sessions').iterdir()],
                         ['prepare-20260101-000000'])

    def test_restore_requires_an_original_slot_a_when_the_session_captured_engineering(self):
        engineering = support.build_prep_session(
            self.state_dir / 'sessions' / 'prepare-20260102-000000',
            userdata_sectors=8, abl_a=self.factory, factory_sha=support.sha(self.factory))
        with self.assertRaisesRegex(restore.RestoreError, 'engineering ABL'):
            bridge.command_restore(**self.common(session=engineering.root))

    def test_restore_writes_in_one_session_and_resets_progress(self):
        self.seed('identify', 'prepare', 'verify_root', 'install')
        recorded = {}

        def fake_restore(plan, output, target, loader, reset=True, include_userdata=True):
            recorded.update(plan=plan, output=Path(output), target=target,
                            loader=Path(loader), reset=reset,
                            include_userdata=include_userdata)
            return {'ok': True, 'mode': 'stock-restore'}

        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.restore, 'run_restore', side_effect=fake_restore):
            payload = bridge.command_restore(**self.common(yes=True))
        self.assertTrue(payload['ok'])
        self.assertEqual(recorded['target'].serial, support.DEVICE_SERIAL)
        self.assertEqual(recorded['loader'].name, 'prog_ufs_firehose_sm8550.elf')
        self.assertTrue(recorded['output'].name.startswith('restore-'))
        self.assertTrue(recorded['output'].parent == self.state_dir / 'sessions')
        self.assertTrue(recorded['include_userdata'])
        self.assertEqual(prepare.load(self.path)['steps'], {})

    def test_restore_can_skip_userdata(self):
        with self.inventory(EDL_INVENTORY), mock.patch.object(
                bridge.restore, 'run_restore', return_value={'ok': True}) as runner:
            bridge.command_restore(**self.common(yes=True, include_userdata=False))
        self.assertFalse(runner.call_args.kwargs['include_userdata'])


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
        self.assertIn('identify', payload['error'])

    def test_cli_reset_and_restore_errors_are_json(self):
        reset = self.run_cli('reset', '--state-dir', str(self.state_dir))
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertTrue(json.loads(reset.stdout)['ok'])
        restore_result = self.run_cli('restore', '--state-dir', str(self.state_dir))
        self.assertEqual(restore_result.returncode, 1)
        self.assertIn('no preparation session', json.loads(restore_result.stdout)['error'])


if __name__ == '__main__':
    unittest.main()
