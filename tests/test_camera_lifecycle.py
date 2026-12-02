"""Exercise the physical adapter's stop, map check, journal, and parking order with fake services."""
from contextlib import contextmanager
import hashlib
import json
import shutil
from pathlib import Path
import unittest
from unittest.mock import patch

import test_lifecycle as fixture
from test_lifecycle import PACKAGES
from camera_lifecycle import CameraDevice, GUI_NAMES, OLD_LINKS, OLD_UNITS, SHARED_GUI
from packages import BASE, STATE


class ServiceFixture:
    def __init__(self, root):
        self.root = root
        self.events = []
        self.running = True
        self.foundation = False
        self.native = self
        self.old_manifest = {}

    def service_generation(self):
        return {name: ([('1', '2')] if self.running else []) for name in
                ('qmmf-server', 'dji_camera3', *GUI_NAMES)}

    def sdk_idle_status(self):
        return {'ok': self.running, 'mode': 5, 'state': 0}

    def preflight_idle(self):
        if not self.running:
            raise RuntimeError('fixture services stopped')
        return {'sdk': self.sdk_idle_status(), 'generation': self.service_generation()}

    def current_boot_id(self):
        return 'synthetic-running-generation'

    def validate(self):
        return self.old_manifest

    def maps_ok(self, generation, installed):
        return installed and self.running

    def owned_stock_inventory(self):
        return []

    def prepare_idle_aod_exit(self, generation):
        self.events.append('idle')

    def active(self, unit):
        return self.foundation and unit == 'a5-foundation'

    def command(self, *args):
        if args == ('systemctl', 'stop', 'a5-foundation'):
            self.foundation = False
        if args == ('systemctl', 'start', 'a5-foundation'):
            self.foundation = True
            state = json.loads((self.root / STATE).read_text())
            ready = {'protocol': 2, 'ready': True,
                     'packages': {key: row['version'] for key, row in state['packages'].items()}}
            (self.root / 'run/a5-2x/foundation-status.json').write_text(json.dumps(ready))

    def stop_services(self):
        self.events.append('stop')
        self.running = False

    def start_services(self, installed, zoom):
        self.events.append('old-start' if installed else 'start')
        self.running = True

    def readonly_system(self):
        return False

    @contextmanager
    def writable_system(self, _):
        yield

    def private_directory(self, path, create=False):
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)


class CameraAdapterTests(unittest.TestCase):
    assert_protected = fixture.PackageLifecycle.assert_protected

    def setUp(self):
        fixture.PackageLifecycle.setUp(self)
        root = self.root
        self.stage = root / 'data/local/a5-foundation-test.1234567890abcdef'
        self.stage.mkdir()
        (self.stage / 'target-profile.json').write_bytes((root / '.a5-fixture.json').read_bytes())
        (root / 'run/a5-2x').mkdir(parents=True, mode=0o700)
        self.services = ServiceFixture(root)
        self.camera = CameraDevice(self.stage, self.services, root=root)

    def mock_maps(self, _at, _generation, name):
        library = self.root / SHARED_GUI.lstrip('/')
        if name in GUI_NAMES and self.services.foundation:
            return {SHARED_GUI: str(library.stat().st_ino)}
        return {}

    def test_adapter_install_and_uninstall_reloads_after_stop(self):
        with patch('camera_lifecycle.mapped', side_effect=self.mock_maps):
            install = self.camera.change(install=PACKAGES)
            self.assertTrue(install['boot']['a5CLI'])
            self.assertEqual(self.services.events, ['idle', 'stop', 'start'])
            uninstall = self.camera.change(remove=['a5CLI', 'foundation'])
            self.assertFalse(uninstall['boot']['foundation'])
        self.assertEqual(self.services.events, ['idle', 'stop', 'start', 'idle', 'stop', 'start'])
        self.assert_protected()

    def test_adapter_stops_consumers_again_before_health_rollback(self):
        def failed(_boot):
            raise RuntimeError('health denied after restarting consumers')

        with patch('camera_lifecycle.mapped', side_effect=self.mock_maps):
            with self.assertRaisesRegex(RuntimeError, 'health denied'):
                self.camera.change(install=PACKAGES, check=failed)
        self.assertEqual(self.services.events, ['idle', 'stop', 'start', 'stop', 'start'])
        self.assertFalse((self.root / STATE).exists())
        self.assert_protected()

    def test_aod_rejection_leaves_live_candidate_and_no_pending(self):
        with patch('camera_lifecycle.mapped', side_effect=self.mock_maps):
            result = self.camera.change(install=PACKAGES)
            self.assertTrue(result['boot']['a5CLI'])
            self.services.events.clear()
            with patch.object(self.services, 'prepare_idle_aod_exit',
                              side_effect=RuntimeError('both panels still in Idle AOD')):
                with self.assertRaisesRegex(RuntimeError, 'still in Idle AOD'):
                    self.camera.change(remove=['a5CLI', 'foundation'])
            self.assertEqual(self.services.events, [])
            self.assertFalse(self.camera.pending.exists())
            self.assertTrue(self.camera.observe(fixture.read_state(self.root))['a5CLI'])

    def test_legacy_park_then_candidate_roundtrip_then_exact_restore(self):
        def at(path):
            return self.root / path.lstrip('/')

        for name in sorted(OLD_UNITS):
            at(name).parent.mkdir(parents=True, exist_ok=True)
            at(name).write_text('synthetic rc.27 unit ' + name)
        for name, target in OLD_LINKS.items():
            at(name).parent.mkdir(parents=True, exist_ok=True)
            at(name).symlink_to(at(target))
        lut = at(f'/{BASE}/builtin-labels.json')
        lut.write_bytes(b'actual user LUT labels')
        manifest = {'schema': 'a5-standalone-2x-v1',
                    'verified_files': {f'/{BASE}/builtin-labels.json': 'old-stale-pin'},
                    'persistent_units': {name: hashlib.md5(at(name).read_bytes()).hexdigest() for name in OLD_UNITS},
                    'enable_links': OLD_LINKS}
        self.services.old_manifest = manifest
        at(f'/{BASE}/manifest.json').write_text(json.dumps(manifest))
        at(f'/{BASE}/open-release.json').write_text('{"version":"0.2.0-rc.27"}')
        original = at(f'/{BASE}').stat().st_ino
        with patch('camera_lifecycle.mapped', side_effect=self.mock_maps):
            self.assertEqual(self.camera.park()['phase'], 'parked')
            self.assertFalse(at(f'/{BASE}').exists())
            parked = at(f'/{BASE}.a5-park-1234567890abcdef')
            prior = parked.with_suffix('.previous-inode')
            parked.rename(prior)
            shutil.copytree(prior, parked)
            parked_inode = parked.stat().st_ino
            self.assertNotEqual(parked_inode, original)
            self.camera.change(install=PACKAGES)
            with self.assertRaisesRegex(RuntimeError, 'remove candidate'):
                self.camera.restore()
            self.camera.change(remove=['a5CLI', 'foundation'])
            restored = self.camera.restore()
            self.assertEqual(restored['phase'], 'restored')
            self.assertEqual(restored['lut_pins_repaired'], [f'/{BASE}/builtin-labels.json'])
            self.assertEqual(lut.read_bytes(), b'actual user LUT labels')
            current = json.loads(at(f'/{BASE}/manifest.json').read_text())
            self.assertEqual(current['verified_files'][f'/{BASE}/builtin-labels.json'],
                             hashlib.md5(lut.read_bytes()).hexdigest())
        self.assertEqual(at(f'/{BASE}').stat().st_ino, parked_inode)
        for name, target in OLD_LINKS.items():
            self.assertEqual(at(name).resolve(), at(target))
        self.assert_protected()
