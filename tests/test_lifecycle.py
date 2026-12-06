import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'foundation/host'))
from lifecycle import ALLOWED, FIXTURE_FILES, FixtureDevice, create_fixture, read_state
from packages import BASE, CLI, FOUNDATION_LEGACY as FOUNDATION, PROFILE, STATE, build_archive, load_archive
from file_transaction import File

DIST = Path(os.environ.get('A5_ARTIFACTS', REPO / 'dist/workbench-acceptance')).absolute()
PACKAGES = [DIST / f'{name}-{version}-{PROFILE}.tar.gz' for name, version in (('a5-foundation', '0.4.2'), ('a5CLI', '0.4.0'))]


def load_python(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PackageLifecycle(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='a5-offline-')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.device = create_fixture(self.folder / 'device')
        self.root = self.device.root
        self.user = self.root / BASE / 'user-selection.json'
        self.media = self.root / 'mnt/media_rw/emulated/DCIM/user.jpg'
        for path in (self.user, self.media):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'synthetic user fixture bytes')
        self.protected = (self.user, self.media, *(self.root / 'usr/bin' / n for n in FIXTURE_FILES))
        self.original = {path: path.read_bytes() for path in self.protected}

    def install(self):
        return self.device.change(install=PACKAGES)

    def assert_protected(self):
        self.assertEqual({path: path.read_bytes() for path in self.protected}, self.original)

    def test_install_cold_boot_and_ordered_uninstall(self):
        result = self.install()
        self.assertEqual(result['phase'], 'committed')
        self.assertEqual(result['packages'], {'foundation': '0.4.2', 'a5CLI': '0.4.0'})
        env = self.root / 'run/a5-2x/foundation-scene.enabled'
        notify = env.with_name('ui-scene.notify')
        self.assertEqual(notify.read_bytes(), bytes(16))
        inode = notify.stat().st_ino
        self.device.boot(read_state(self.root))
        self.assertEqual(notify.stat().st_ino, inode)
        shutil.rmtree(self.root / 'run')
        boot = self.device.boot(read_state(self.root))
        self.assertTrue(boot['a5CLI'])
        self.assertTrue(notify.is_file())
        self.assertEqual(env.read_bytes(), b'1\n')
        self.assertFalse(any(self.root.glob(f'{BASE}/**/*.a5lt')))
        for name in ('a5CLI/a5CLI', 'bin/a5cli', 'bin/c5', 'c5'):
            result = subprocess.check_output([str(self.root / BASE / name), 'help'], text=True)
            self.assertIn('a5CLI — Action 5 CLI', result)
        with self.assertRaisesRegex(ValueError, 'a5CLI requires Foundation'):
            self.device.change(remove=['foundation'])
        self.assertEqual(self.device.change(remove=['a5CLI'])['packages'], {'foundation': '0.4.2'})
        self.assertTrue(env.exists())
        self.assertFalse(notify.exists())
        self.assertTrue(all((self.root / name).is_file() for name in FOUNDATION))
        self.assertEqual(self.device.change(remove=['foundation'])['packages'], {})
        self.assertFalse(any((self.root / name).exists() for name in ALLOWED))
        self.assertFalse(any((self.root / 'run/a5-2x').iterdir()))
        self.assert_protected()

    def test_foundation_only_and_missing_dependency(self):
        with self.assertRaisesRegex(ValueError, 'a5CLI requires Foundation'):
            self.device.change(install=PACKAGES[1:])
        self.assertFalse(any((self.root / name).exists() for name in ALLOWED))
        result = self.device.change(install=PACKAGES[:1])
        self.assertEqual(result['packages'], {'foundation': '0.4.2'})
        self.assertFalse(result['boot']['a5CLI'])
        self.assertTrue((self.root / 'run/a5-2x/foundation-scene.enabled').exists())

    def run_interrupted(self, operation):
        code = '''
import os, sys
sys.path.insert(0, sys.argv[1])
from lifecycle import FixtureDevice
device = FixtureDevice(sys.argv[2])
def interrupt(index):
    if index == 1:
        os._exit(73)
change = {'install': sys.argv[4:]} if sys.argv[3] == 'install' else {'remove': ['a5CLI']}
device.change(after_write=interrupt, **change)
'''
        completed = subprocess.run([sys.executable, '-c', code, str(REPO / 'foundation/host'),
                                    str(self.root), operation, *map(str, PACKAGES)], check=False)
        self.assertEqual(completed.returncode, 73)
        self.assertEqual(self.device.transaction().load()['phase'], 'applying')
        self.assertEqual(self.device.recover()['phase'], 'rolled-back')
        self.assertFalse(self.device.pending.exists())

    def test_process_interruption_first_install(self):
        self.run_interrupted('install')
        self.assertEqual(read_state(self.root), {})
        self.assertFalse(any((self.root / name).exists() for name in ALLOWED))
        self.assertEqual(self.device.recover()['phase'], 'no-pending')
        self.assert_protected()
        self.install()

    def test_process_interruption_uninstall(self):
        self.install()
        before = {name: (self.root / name).read_bytes() for name in ALLOWED
                  if (self.root / name).is_file()}
        self.run_interrupted('uninstall')
        self.assertEqual({name: (self.root / name).read_bytes() for name in ALLOWED
                  if (self.root / name).is_file()}, before)
        self.assert_protected()

    def test_health_failure_rolls_back_update(self):
        self.install()
        _, payload = load_archive(PACKAGES[1])
        entry = f'{BASE}/a5CLI/a5CLI'
        payload[entry] = File(payload[entry].data + b'\n# update fixture\n', payload[entry].mode)
        control = f'{BASE}/a5CLI/c5_ui_control.py'
        payload[control] = File(b'# reviewed UI action helper fixture\n', 0o644)
        newer = self.folder / 'update.tar.gz'
        build_archive(newer, 'a5CLI', '0.4.1', payload)
        previous = {name: (self.root / name).read_bytes() for name in ALLOWED
                  if (self.root / name).is_file()}

        def fail_after_boot(boot):
            self.assertTrue(boot['a5CLI'])
            self.assertEqual(read_state(self.root)['a5CLI']['version'], '0.4.1')
            raise RuntimeError('injected health rejection')

        with self.assertRaisesRegex(RuntimeError, 'injected health rejection'):
            self.device.change(install=[newer], check=fail_after_boot)
        self.assertEqual({name: (self.root / name).read_bytes() for name in ALLOWED
                  if (self.root / name).is_file()}, previous)
        self.assertEqual(self.device.change(install=[newer])['packages']['a5CLI'], '0.4.1')
        self.assert_protected()

    def test_boot_rejects_firmware_mismatch_and_clears_enable(self):
        self.install()
        firmware = self.root / 'usr/bin/dji_gui_on_disp0'
        firmware.write_bytes(b'fixture different firmware')
        with self.assertRaisesRegex(ValueError, 'unsupported firmware component'):
            self.device.boot(read_state(self.root))
        self.assertFalse((self.root / 'run/a5-2x/foundation-scene.enabled').exists())

    def test_refuses_non_owned_bytes_and_indirect_paths(self):
        clash = self.root / next(iter(CLI))
        clash.parent.mkdir(parents=True)
        clash.write_bytes(b'outside installer ownership')
        with self.assertRaisesRegex(RuntimeError, 'CAS mismatch'):
            self.install()
        self.assertEqual(clash.read_bytes(), b'outside installer ownership')
        clash.unlink()
        clash.parent.rmdir()
        clash.parent.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'indirect transaction path'):
            self.install()
        self.assertFalse((self.root / STATE).exists())

    def test_archive_validation(self):
        bad = self.folder / 'bad.tar.gz'
        with tarfile.open(bad, 'w:gz') as out:
            item = tarfile.TarInfo('../outside')
            item.size = 1
            out.addfile(item, io.BytesIO(b'X'))
        with self.assertRaisesRegex(ValueError, 'invalid archive entry'):
            self.device.change(install=[bad])
        with tarfile.open(PACKAGES[0], 'r:gz') as original, tarfile.open(bad, 'w:gz') as out:
            for item in original:
                data = original.extractfile(item).read()
                if item.name.endswith('profile.json'):
                    data += b'X'
                    item.size = len(data)
                out.addfile(item, io.BytesIO(data))
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            self.device.change(install=[bad])
        self.assertFalse(any((self.root / name).exists() for name in ALLOWED))

    def test_installed_diagnostics_and_double_display_transport(self):
        self.install()
        run = self.root / 'run/a5-2x'
        cli = self.root / BASE / 'a5CLI'
        diagnostic = load_python(cli / 'c5_diagnostics.py')
        with patch.object(diagnostic, 'RUN', run):
            self.assertEqual(diagnostic.foundation_status(),
                             {'ready': True, 'protocol': 2, 'packages': {
                                 'foundation': '0.4.2', 'a5CLI': '0.4.0'}})
        responder = self.folder / 'scene-fixture'
        subprocess.run([os.environ.get('A5_ZIG', 'zig'), 'cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-I', str(REPO / 'foundation/runtime'), f'-DA5_RUN="{run}"',
                        str(REPO / 'foundation/runtime/scene.c'), str(REPO / 'tests/scene_fixture.c'),
                        '-o', str(responder)], check=True)
        script = load_python(cli / 'c5_ui_scene.py')
        fd = os.open(run, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with subprocess.Popen([str(responder), '0']) as rear, subprocess.Popen([str(responder), '1']) as front:
                with patch.object(script, 'usb_connected', return_value=True):
                    result = script.capture_locked(fd)
                self.assertEqual(rear.wait(timeout=4), 0)
                self.assertEqual(front.wait(timeout=4), 0)
        finally:
            os.close(fd)
        self.assertEqual(result['status'], 'complete', result)
        self.assertEqual([screen['display'] for screen in result['screens']], [0, 1])
        self.assertEqual((run / 'ui-scene.notify').read_bytes(), bytes(16))
        self.assertFalse(list(run.glob('ui-scene-*.json')))
        self.assertFalse((run / 'ui-scene.request').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
