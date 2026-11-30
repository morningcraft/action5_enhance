"""Boot verification must prove identity, root and healthy native services."""
import json
import sys
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'foundation/prep'))
import boot

SERIAL = 'A1B2C3D4'
MODEL = 'qcs8550_ac204'
INVENTORY = {'mode': 'ordinary', 'ordinary': [{'serial': SERIAL, 'location': '01240000'}]}
ADB = ('List of devices attached\nplaceholder device product:qcs8550_ac204 '
       'usb:19136512X transport_id:7\n')


def snapshot(**values):
    result = {'uid': 0, 'boot_id': 'boot-1', 'base_exists': True, 'ledger_exists': True,
              'launch_exists': True, 'files': {},
              'services': {name: {'ActiveState': 'active', 'SubState': 'running', 'MainPID': '99'}
                           for name in boot.SERVICES}}
    result.update(values)
    return result


class BootTests(unittest.TestCase):
    def shell(self, value):
        return lambda _target, command, **_kwargs: ('uid=0(root)' if command == 'id' else json.dumps(value))

    def verify(self, value, **kwargs):
        return boot.verify(SERIAL, MODEL, lambda: INVENTORY, lambda: ADB,
                           self.shell(value), timeout=0, **kwargs)

    def test_no_adb_never_succeeds_and_never_attempts_shell(self):
        shell = mock.Mock(side_effect=AssertionError('must not touch ADB'))
        result = boot.verify(SERIAL, MODEL, lambda: {'mode': 'none'}, lambda: '', shell, timeout=0)
        self.assertEqual(result['status'], 'needs_replug')
        shell.assert_not_called()

    def test_checks_complete_service_snapshot(self):
        self.assertEqual(self.verify(snapshot())['status'], 'ok')
        broken = snapshot()
        broken['services']['gui.service']['MainPID'] = '0'
        self.assertEqual(self.verify(broken)['status'], 'failed')
        broken['services'].pop('gui.service')
        self.assertEqual(self.verify(broken)['status'], 'failed')

    def test_strict_cmdline_requires_both_exact_fields(self):
        good = snapshot(cmdline='quiet mp_state=engineering androidboot.secure_debug=1')
        checked = self.verify(good, require_cmdline=True)
        self.assertEqual(checked['status'], 'ok')
        self.assertTrue(checked['cmdline_valid'])
        self.assertTrue(checked['root'])
        self.assertEqual(checked['services'], good['services'])
        bad = self.verify(snapshot(cmdline='mp_state=production androidboot.secure_debug=1'),
                          require_cmdline=True)
        self.assertEqual(bad['reason'], 'cmdline-mismatch')
        missing = self.verify(snapshot(), require_cmdline=True)
        self.assertEqual(missing['reason'], 'cmdline-mismatch')

    def test_strict_cmdline_rejects_contradictory_repeated_keys(self):
        engineering_and_production = snapshot(
            cmdline='mp_state=engineering mp_state=production androidboot.secure_debug=1')
        conflict = self.verify(engineering_and_production, require_cmdline=True)
        self.assertEqual(conflict['reason'], 'cmdline-mismatch')
        self.assertFalse(conflict['cmdline_valid'])
        secure_debug_conflict = snapshot(
            cmdline='mp_state=engineering androidboot.secure_debug=1 androidboot.secure_debug=0')
        self.assertFalse(boot.cmdline_valid(secure_debug_conflict))

    def test_other_camera_and_other_usb_transport_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'differs'):
            boot.select_target('DEADBEEF', INVENTORY, ADB, MODEL)
        with self.assertRaisesRegex(ValueError, 'location'):
            boot.select_target(SERIAL, INVENTORY, ADB.replace('19136512X', '999'), MODEL)

    def test_root_is_checked_before_snapshot(self):
        calls = []
        def shell(_target, command, **_kwargs):
            calls.append(command)
            return 'uid=2000(shell)'
        result = boot.verify(SERIAL, MODEL, lambda: INVENTORY, lambda: ADB, shell, timeout=0)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(calls, ['id'])

    def test_orphan_redirects_offer_a_repair(self):
        value = snapshot(launch_exists=False,
                         files={boot.DROPINS[0]: {'references_launch': True}})
        result = self.verify(value)
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(result['repair_available'])
        self.assertEqual(boot.data_guard(value)['extensions_installed'], True)

    def test_guard_unknown_does_not_assume_uninstalled(self):
        self.assertIsNone(boot.data_guard()['extensions_installed'])
        self.assertEqual(boot.data_guard()['status'], 'unknown')
        self.assertFalse(boot.data_guard(snapshot(base_exists=False, ledger_exists=False))['extensions_installed'])

    def test_timeout_is_bounded_and_has_no_reset_or_write_callbacks(self):
        ticks = [0]
        def sleep(seconds): ticks[0] += seconds
        result = boot.verify(SERIAL, MODEL, lambda: {'mode':'none'}, lambda: '', self.shell(snapshot()),
                             timeout=3, clock=lambda: ticks[0], sleep=sleep)
        self.assertEqual(result['status'], 'needs_replug')
        self.assertEqual(ticks[0], 3)
        with self.assertRaises(ValueError):
            boot.verify(SERIAL, MODEL, lambda: {}, lambda: '', None, timeout=121)

    def test_repair_refuses_intact_launcher(self):
        with self.assertRaisesRegex(ValueError, 'missing launch.sh'):
            boot.repair(SERIAL, MODEL, lambda: INVENTORY, lambda: ADB, self.shell(snapshot()))

    def test_strict_repair_stops_before_repair_script_for_bad_cmdline(self):
        before = snapshot(launch_exists=False,
                          files={boot.DROPINS[0]: {'references_launch': True}},
                          cmdline='mp_state=production androidboot.secure_debug=1')
        calls = []
        def shell(_target, command, **_kwargs):
            calls.append(command)
            return 'uid=0(root)' if command == 'id' else json.dumps(before)
        with self.assertRaisesRegex(ValueError, 'cmdline mismatch'):
            boot.repair(SERIAL, MODEL, lambda: INVENTORY, lambda: ADB, shell,
                        require_cmdline=True)
        self.assertEqual(calls, ['id', boot.PYTHON_STDIN])

    def test_cmdline_mismatch_does_not_offer_native_repair(self):
        bad = snapshot(launch_exists=False, files={boot.DROPINS[0]: {'references_launch': True}},
                       cmdline='mp_state=production androidboot.secure_debug=1')
        result = self.verify(bad, require_cmdline=True)
        self.assertFalse(result['repair_available'])

    def test_repair_records_before_after_and_ro_failure(self):
        before = snapshot(launch_exists=False, files={boot.DROPINS[0]: {'references_launch': True}})
        values = iter([json.dumps(before), json.dumps({'root_readonly_restored': False, 'error': 'ro failed'}),
                       json.dumps(snapshot())])
        def shell(_target, command, **_kwargs):
            return 'uid=0(root)' if command == 'id' else next(values)
        result = boot.repair(SERIAL, MODEL, lambda: INVENTORY, lambda: ADB, shell)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['repair']['before'], before)
        self.assertIn('ro failed', result['message'])


class RepairPayloadTests(unittest.TestCase):
    """Exercise the exact target Python payload with a sandbox filesystem."""
    def setUp(self):
        import tempfile
        self.folder = tempfile.TemporaryDirectory(prefix='a5-repair-payload-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.calls = []
        for name in (*boot.DROPINS, *boot.OWNED_UNITS):
            path = self.root / name.lstrip('/')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('[Service]\nExecStart=/data/local/a5-2x/foundation/launch.sh\n')
        (self.root / 'data/local').mkdir(parents=True)

    def execute(self, fail_ro=False):
        import contextlib
        import io
        import os
        from types import SimpleNamespace
        real_stat = Path.stat
        real_lstat = Path.lstat
        def root_owned(value):
            items = list(value)
            items[4] = 0
            return os.stat_result(items)
        def mapped(value):
            target = Path(value)
            return self.root / str(target).lstrip('/') if target.is_absolute() and not target.is_relative_to(self.root) else target
        def run(args, **_kwargs):
            self.calls.append(args)
            fail = fail_ro and args[:3] == ['mount','-o','remount,ro']
            return SimpleNamespace(returncode=int(fail), stdout='', stderr='injected ro failure' if fail else '')
        out = io.StringIO()
        with mock.patch('pathlib.Path', side_effect=mapped), \
                mock.patch.object(Path, 'stat', lambda p, **kw: root_owned(real_stat(p, **kw))), \
                mock.patch.object(Path, 'lstat', lambda p: root_owned(real_lstat(p))), \
                mock.patch('os.geteuid', return_value=0), \
                mock.patch('subprocess.run', side_effect=run), contextlib.redirect_stdout(out):
            exec(compile(boot.REPAIR_SCRIPT, '<repair-payload>', 'exec'), {})
        return json.loads(out.getvalue())

    def test_exact_payload_backs_up_disables_only_owned_files_and_remounts_ro(self):
        unrelated = self.root/'usr/lib/systemd/system/unrelated.service'
        unrelated.write_text('keep')
        result = self.execute()
        self.assertEqual(len(result['disabled']), 6)
        self.assertEqual(len(result['files']), 6)
        self.assertTrue(result['root_readonly_restored'])
        self.assertEqual(unrelated.read_text(), 'keep')
        self.assertEqual(self.calls[-1], ['mount','-o','remount,ro','/'])
        for row in result['files'].values():
            self.assertTrue(Path(row['backup']).is_file())

    def test_payload_refuses_unrecognized_dropin_before_stopping_services(self):
        path = self.root / boot.DROPINS[0].lstrip('/')
        path.write_text('unrelated override')
        with self.assertRaisesRegex(RuntimeError, 'unrecognized'):
            self.execute()
        self.assertEqual(self.calls, [])
        self.assertTrue(path.is_file())

    def test_remount_ro_failure_is_in_the_saved_receipt(self):
        result = self.execute(fail_ro=True)
        self.assertFalse(result['root_readonly_restored'])
        self.assertIn('remount ro failed', result['error'])
        self.assertEqual(json.loads((Path(result['backup'])/'repair.json').read_text()), result)


class InterruptedRepairTests(RepairPayloadTests):
    def test_resume_after_all_dropins_renamed_reloads_starts_and_restores_ro(self):
        self.execute()
        active = self.root / 'data/local/a5-prep-repair/active.json'
        pointer = json.loads(active.read_text())
        pointer['phase'] = 'repairing'
        active.write_text(json.dumps(pointer))
        for name in boot.DROPINS:
            self.assertFalse((self.root / name.lstrip('/')).exists())
        self.calls.clear()
        result = self.execute()
        self.assertTrue(result['resumed'])
        self.assertTrue(result['root_readonly_restored'])
        self.assertIn(['systemctl', 'daemon-reload'], self.calls)
        self.assertEqual(json.loads(active.read_text())['phase'], 'complete')


class IdentityAndDeadlineRegressionTests(BootTests):
    def test_missing_topology_cannot_match_generic_adb_serial(self):
        inventory = {'mode': 'ordinary', 'ordinary': [{'serial': SERIAL}]}
        with self.assertRaisesRegex(ValueError, 'cannot identify'):
            boot.select_target(SERIAL, inventory, ADB, MODEL)
        identified = ADB.replace('placeholder', SERIAL)
        self.assertIsNotNone(boot.select_target(SERIAL, inventory, identified, MODEL))

    def test_late_inventory_cannot_report_success(self):
        ticks = [0]
        def inventory():
            ticks[0] = 121
            return INVENTORY
        shell = mock.Mock(side_effect=AssertionError('late snapshot must not be read'))
        result = boot.verify(SERIAL, MODEL, inventory, lambda: ADB, shell,
                             timeout=120, clock=lambda: ticks[0])
        self.assertEqual(result['status'], 'needs_replug')
        shell.assert_not_called()


if __name__ == '__main__':
    unittest.main()
