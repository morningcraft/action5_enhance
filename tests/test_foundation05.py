"""Versioned Foundation package/boot checks; all inputs are isolated fixtures."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'foundation/host'))
from file_transaction import File
from packages import (BASE, FOUNDATION, FOUNDATION_LEGACY, PROFILE, STATE,
                      build_archive, layout_for, load_archive)


def load_boot():
    spec = importlib.util.spec_from_file_location('foundation05_boot', REPO / 'foundation/runtime/boot.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Foundation05Tests(unittest.TestCase):
    def test_legacy_archive_loads_with_legacy_layout(self):
        archive = (REPO / 'dist/workbench-acceptance' /
                   f'a5-foundation-0.4.2-{PROFILE}.tar.gz')
        manifest, payload = load_archive(archive)
        self.assertEqual(manifest['version'], '0.4.2')
        self.assertEqual({name: item.mode for name, item in payload.items()}, FOUNDATION_LEGACY)
        self.assertIs(layout_for('foundation', '0.4.2'), FOUNDATION_LEGACY)

    def test_new_layout_and_boot_pin_tamper_rejection(self):
        boot = load_boot()
        with tempfile.TemporaryDirectory(prefix='a5-foundation05-') as folder:
            root = Path(folder).resolve()
            payload = {}
            for name, mode in FOUNDATION.items():
                data = ('fixture:' + name).encode()
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                target.chmod(mode)
                payload[name] = File(data, mode)
            manifest = {'id': 'foundation', 'version': '0.5.0', 'protocol': 2,
                        'profile': PROFILE,
                        'files': [{'path': name, **item.pin()} for name, item in sorted(payload.items())]}
            state = root / STATE
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text(json.dumps({'protocol': 2, 'profile': PROFILE,
                                        'packages': {'foundation': manifest}}))
            state.chmod(0o600)
            self.assertEqual(boot.verify(root, {'id': PROFILE, 'abi': {}})['foundation']['version'], '0.5.0')
            policy = root / f'{BASE}/foundation/liba5_capability_policy.so'
            policy.write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError, 'package file differs'):
                boot.verify(root, {'id': PROFILE, 'abi': {}})

    def test_boot_rejects_non_four_package_identity(self):
        boot = load_boot()
        with tempfile.TemporaryDirectory(prefix='a5-foundation05-') as folder:
            root = Path(folder).resolve()
            state = root / STATE
            state.parent.mkdir(parents=True)
            state.write_text(json.dumps({'protocol': 2, 'profile': PROFILE, 'packages': {
                'foundation': {'id': 'foundation', 'protocol': 2, 'profile': PROFILE, 'files': []},
                'foreign': {'id': 'foreign', 'protocol': 2, 'profile': PROFILE, 'files': []},
            }}))
            state.chmod(0o600)
            with self.assertRaisesRegex(ValueError, 'invalid active package state'):
                boot.verify(root, {'id': PROFILE, 'abi': {}})

    def test_new_archive_registers_every_runtime_file(self):
        payload = {name: File(('fixture:' + name).encode(), mode) for name, mode in FOUNDATION.items()}
        with tempfile.TemporaryDirectory(prefix='a5-foundation05-') as folder:
            archive = Path(folder) / 'foundation.tar.gz'
            manifest = build_archive(archive, 'foundation', '0.5.0', payload)
            loaded, files = load_archive(archive)
        self.assertEqual(loaded, manifest)
        self.assertEqual(set(files), set(FOUNDATION))


if __name__ == '__main__':
    unittest.main()
