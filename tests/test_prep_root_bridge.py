"""Saved route selection and root-flow JSON contracts, entirely offline."""
import json
from pathlib import Path
from unittest import mock
import unittest

from test_prep_bridge import BridgeCase, EDL_INVENTORY, ORDINARY_INVENTORY
import prep_support as support
from prep_support import bridge, prepare
import routes


class RootBridgeTests(BridgeCase):
    def test_old_default_stays_selected_until_explicit_route_change(self):
        with self.inventory(ORDINARY_INVENTORY):
            result = bridge.command_status(**self.common())
        self.assertEqual(result['route']['id'], routes.LEGACY_ROUTE)
        self.assertFalse(self.path.exists())
        self.assertEqual({row['id'] for row in result['routes']},
                         {routes.LEGACY_ROUTE, routes.SELF_BUILT_ROUTE})

    def test_select_new_route_preserves_identity_and_uses_only_builtin_materials(self):
        self.seed('identify')
        result = bridge.command_route(state_dir=self.state_dir, route=routes.SELF_BUILT_ROUTE)
        self.assertEqual(result['route']['id'], routes.SELF_BUILT_ROUTE)
        self.assertEqual(prepare.load(self.path)['serial'], support.DEVICE_SERIAL)
        with self.inventory(EDL_INVENTORY):
            result = bridge.command_status(**self.common(manifest_path=None))
        self.assertFalse(result['materials']['ready'])
        self.assertNotIn('devinfo_unlocked.bin', result['materials']['missing'])
        self.assertNotIn('userdata.img', result['materials']['missing'])
        self.assertEqual(result['route']['devinfo_mode'], 'minimal-unlock')

    def test_arbitrary_route_and_submitted_route_switch_are_refused(self):
        with self.assertRaises((ValueError, RuntimeError)):
            bridge.command_route(state_dir=self.state_dir, route='/tmp/override.json')
        self.assertFalse(self.path.exists())
        self.seed('identify', 'prepare')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(bridge.BridgeError, 'session exists'):
            bridge.command_route(state_dir=self.state_dir, route=routes.SELF_BUILT_ROUTE)
        self.assertEqual(self.path.read_bytes(), before)

    def test_new_route_refuses_userdata_and_manifest_override_before_session(self):
        self.seed('identify')
        bridge.command_route(state_dir=self.state_dir, route=routes.SELF_BUILT_ROUTE)
        with self.inventory(EDL_INVENTORY), mock.patch.object(bridge.edl, 'run_unlock') as writer:
            with self.assertRaisesRegex(bridge.BridgeError, 'userdata'):
                bridge.command_unlock(**self.common(manifest_path=None, include_userdata=True,
                                                     confirm_userdata=support.DEVICE_SERIAL))
            with self.assertRaisesRegex(bridge.BridgeError, 'built-in'):
                bridge.command_unlock(**self.common())
        writer.assert_not_called()

    def test_new_boot_verification_requires_cmdline_and_exposes_outcome(self):
        self.seed('identify')
        bridge.command_route(state_dir=self.state_dir, route=routes.SELF_BUILT_ROUTE)
        self.seed_preserving_route()
        result = {'status':'ok', 'cmdline':'mp_state=engineering androidboot.secure_debug=1',
                  'root':True, 'services':{}}
        with mock.patch.object(bridge.boot, 'verify', return_value=result) as verify:
            payload = bridge.command_verify_boot(**self.common(timeout=0))
        self.assertTrue(verify.call_args.kwargs['require_cmdline'])
        self.assertTrue(payload['complete'])
        self.assertEqual(payload['cmdline'], result['cmdline'])
        self.assertTrue(payload['root'])

    def seed_preserving_route(self):
        state = prepare.load(self.path)
        prepare.record(self.path, state, 'prepare', 'ok', {'session':str(self.root/'session')})
        state = prepare.load(self.path)
        state['boot_session'] = str(self.root/'session')
        prepare.save(self.path, state)

    def test_usb_state_cli_and_route_cli_do_not_write_partitions(self):
        with mock.patch.object(bridge, 'ensure_runtime'), \
                mock.patch.object(bridge, 'command_route', return_value={'ok':True}) as route, \
                mock.patch('builtins.print'):
            self.assertEqual(bridge.main(['route','--route',routes.SELF_BUILT_ROUTE]),0)
        self.assertEqual(route.call_args.kwargs['route'], routes.SELF_BUILT_ROUTE)
        with mock.patch.object(bridge, 'ensure_runtime'), \
                mock.patch.object(bridge, 'command_usb_state', return_value={'ok':True}) as status, \
                mock.patch('builtins.print'):
            self.assertEqual(bridge.main(['usb-state']),0)
        status.assert_called_once()


class RootManifestTests(unittest.TestCase):
    def test_readable_manifest_matches_the_pinned_route(self):
        path = Path(routes.__file__).parent/'manifests/self-built-engineering-2026-12-01.json'
        self.assertEqual(json.loads(path.read_text()), routes.SELF_BUILT_MANIFEST)

    def test_route_change_between_preview_and_unlock_is_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory(prefix='a5-route-expect-') as folder:
            path = prepare.state_path(folder)
            prepare.record(path,prepare.new_state(),'identify','ok',{},serial=support.DEVICE_SERIAL)
            with self.assertRaisesRegex(bridge.BridgeError,'route changed'):
                bridge.command_unlock(state_dir=folder,expected_route=routes.SELF_BUILT_ROUTE)


if __name__ == '__main__':
    unittest.main()
