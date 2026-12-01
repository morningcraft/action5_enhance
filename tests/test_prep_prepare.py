"""Offline tests for foundation/prep/prepare.py (ordering state machine)."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import prep_support as support
from prep_support import PROFILE, prepare

ROOT_ADB = ('List of devices attached\n'
            '123456789ABCDEF device usb:17891328X product:qcs8550_ac204 transport_id:1\n')


class StateFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-state-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.path = prepare.state_path(self.root)

    def test_state_path_and_default_root(self):
        self.assertEqual(self.path, self.root / 'prepare-state.json')
        self.assertEqual(prepare.state_path(self.root / 'custom.json'), self.root / 'custom.json')
        with mock.patch.dict(os.environ, {prepare.STATE_DIR_ENV: str(self.root)}):
            self.assertEqual(prepare.default_state_root(), self.root)

    def test_missing_state_loads_as_new(self):
        self.assertEqual(prepare.load(self.path), prepare.new_state())

    def test_schema_mismatch_is_rejected(self):
        self.path.write_text(json.dumps({'schema': 99, 'steps': {}}))
        with self.assertRaisesRegex(prepare.PrepError, 'schema'):
            prepare.load(self.path)
        self.path.write_text('not json')
        with self.assertRaisesRegex(prepare.PrepError, 'readable JSON'):
            prepare.load(self.path)

    def test_save_is_atomic_and_round_trips(self):
        state = prepare.new_state()
        prepare.save(self.path, state)
        self.assertEqual(prepare.load(self.path)['schema'], prepare.STATE_SCHEMA)
        self.assertFalse(self.path.with_suffix('.tmp').exists())

    def test_reset_archives_the_previous_progress(self):
        state = prepare.new_state()
        prepare.record(self.path, state, 'identify', 'ok', {'mode': 'ordinary'},
                       serial=support.DEVICE_SERIAL)
        archived = prepare.reset(self.path)
        self.assertEqual(archived['steps'], {})
        history = list((self.root / 'state-history').iterdir())
        self.assertEqual(len(history), 1)
        previous = json.loads(history[0].read_text())
        self.assertEqual(previous['serial'], support.DEVICE_SERIAL)
        self.assertEqual(prepare.load(self.path)['steps'], {})

    def test_reset_without_progress_keeps_no_archive(self):
        prepare.reset(self.path)
        self.assertFalse((self.root / 'state-history').exists())


class PhaseTests(unittest.TestCase):
    def test_phase_classification(self):
        module = prepare
        ordinary = support.make_inventory('ordinary', ordinary=[{'serial': support.DEVICE_SERIAL}])
        self.assertEqual(module.phase(ordinary, '', 'qcs8550_ac204'), 'ordinary')
        self.assertEqual(module.phase(ordinary, ROOT_ADB, 'qcs8550_ac204'), 'root_adb')
        self.assertEqual(module.phase(support.make_inventory('multiple'), ROOT_ADB,
                                      'qcs8550_ac204'), 'multiple')
        self.assertEqual(module.phase(support.make_inventory('edl'), '', 'qcs8550_ac204'), 'edl')
        self.assertEqual(module.phase({'mode': 'absent'}, '', 'qcs8550_ac204'), 'absent')
        # adb may omit product after an engineering reboot; USB location still
        # binds the selected camera's Root ADB transport.
        no_product = ('List of devices attached\n'
                      '123456789ABCDEF device usb:17891328X transport_id:1\n')
        ordinary_with_location = support.make_inventory(
            'ordinary', ordinary=[{'serial': support.DEVICE_SERIAL, 'location': '01110000'}])
        self.assertEqual(module.phase(ordinary_with_location, no_product,
                                      'qcs8550_ac204'), 'root_adb')

    def test_model_is_required(self):
        with self.assertRaisesRegex(prepare.PrepError, 'model'):
            prepare.phase(support.make_inventory('ordinary'), '', '')


class OrderingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-order-')
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'prepare-state.json'
        self.state = prepare.new_state()

    def test_steps_must_follow_the_guarded_order(self):
        with self.assertRaisesRegex(prepare.PrepError, 'step order'):
            prepare.record(self.path, self.state, 'prepare', 'ok')
        prepare.record(self.path, self.state, 'identify', 'ok', serial='a1b2c3d4')
        with self.assertRaisesRegex(prepare.PrepError, 'step order'):
            prepare.record(self.path, self.state, 'install', 'ok')
        with self.assertRaisesRegex(prepare.PrepError, 'step order'):
            prepare.record(self.path, self.state, 'verify_root', 'ok')
        prepare.record(self.path, self.state, 'prepare', 'ok', {'ok': True})
        prepare.record(self.path, self.state, 'verify_root', 'ok')
        prepare.record(self.path, self.state, 'install', 'ok', {'version': 'rc.26'})
        loaded = prepare.load(self.path)
        self.assertEqual(loaded['serial'], 'A1B2C3D4')
        self.assertEqual([loaded['steps'][step]['status'] for step in prepare.STEPS], ['ok'] * 4)

    def test_serial_cannot_change_between_steps(self):
        prepare.record(self.path, self.state, 'identify', 'ok', serial='A1B2C3D4')
        with self.assertRaisesRegex(prepare.PrepError, 'serial'):
            prepare.record(self.path, self.state, 'prepare', 'ok', serial='DEADBEEF')

    def test_unknown_step_or_status_is_rejected(self):
        with self.assertRaisesRegex(prepare.PrepError, 'unknown step'):
            prepare.record(self.path, self.state, 'reboot', 'ok')
        with self.assertRaisesRegex(prepare.PrepError, 'unknown status'):
            prepare.record(self.path, self.state, 'identify', 'done')

    def test_next_step_depends_on_recorded_progress_and_phase(self):
        state = prepare.new_state()
        self.assertEqual(prepare.next_step(state, 'ordinary'), 'identify')
        self.assertIsNone(prepare.next_step(state, 'edl'))
        self.assertIsNone(prepare.next_step(state, 'root_adb'))
        prepare.record(self.path, state, 'identify', 'ok', serial='A1B2C3D4')
        self.assertEqual(prepare.next_step(state, 'edl'), 'prepare')
        self.assertIsNone(prepare.next_step(state, 'ordinary'))
        prepare.record(self.path, state, 'prepare', 'ok')
        self.assertEqual(prepare.next_step(state, 'root_adb'), 'verify_root')
        prepare.record(self.path, state, 'verify_root', 'ok')
        self.assertEqual(prepare.next_step(state, 'root_adb'), 'install')
        prepare.record(self.path, state, 'install', 'ok')
        self.assertIsNone(prepare.next_step(state, 'root_adb'))

    def test_status_reports_labels_and_progress(self):
        prepare.record(self.path, self.state, 'identify', 'ok', serial='A1B2C3D4')
        view = prepare.status(self.path, support.make_inventory('edl'), '', 'qcs8550_ac204')
        self.assertEqual(view['phase'], 'edl')
        self.assertEqual(view['completed'], ['identify'])
        self.assertEqual(view['next'], 'prepare')
        self.assertEqual(view['steps']['install']['label'], prepare.LABELS['install'])
        self.assertEqual(view['steps']['install']['status'], 'pending')


class InstallCallbackTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='a5-prep-install-')
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'prepare-state.json'
        self.state = prepare.new_state()
        prepare.record(self.path, self.state, 'identify', 'ok', serial='A1B2C3D4')
        prepare.record(self.path, self.state, 'prepare', 'ok', {'session': 'session-01'})
        prepare.record(self.path, self.state, 'verify_root', 'ok', {'id': 'uid=0(root)'})

    def test_external_receipt_is_recorded(self):
        receipt = prepare.run_install(self.path, self.state, lambda: {'version': 'rc.26',
                                                                      'packages': ['a5CLI']})
        self.assertEqual(receipt['version'], 'rc.26')
        loaded = prepare.load(self.path)
        self.assertEqual(loaded['steps']['install']['status'], 'ok')
        self.assertEqual(loaded['steps']['install']['receipt']['version'], 'rc.26')

    def test_callback_error_is_recorded_and_re_raised(self):
        def broken():
            raise RuntimeError('device went away')

        with self.assertRaisesRegex(RuntimeError, 'device went away'):
            prepare.run_install(self.path, self.state, broken)
        loaded = prepare.load(self.path)
        self.assertEqual(loaded['steps']['install']['status'], 'failed')
        self.assertIn('device went away', loaded['steps']['install']['receipt']['error'])

    def test_receipt_error_marks_the_install_failed(self):
        with self.assertRaisesRegex(prepare.PrepError, 'reported an error'):
            prepare.run_install(self.path, self.state, lambda: {'error': 'signature mismatch'})
        self.assertEqual(prepare.load(self.path)['steps']['install']['status'], 'failed')

    def test_install_requires_verified_root(self):
        state = prepare.new_state()
        prepare.record(self.path, state, 'identify', 'ok', serial='A1B2C3D4')
        prepare.record(self.path, state, 'prepare', 'ok')
        with self.assertRaisesRegex(prepare.PrepError, prepare.LABELS['verify_root']):
            prepare.run_install(self.path, state, lambda: {'ok': True})


if __name__ == '__main__':
    unittest.main()
