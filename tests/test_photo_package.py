"""Validate the Photo archive, zero-resource catalog and removable scope offline."""
from pathlib import Path
import ctypes
import os
import subprocess
import tarfile
import unittest

import test_lifecycle as common
from packages import BASE, PHOTO, PROFILE
from lifecycle import read_state


class PhotoPackageTests(unittest.TestCase):
    def setUp(self):
        common.PackageLifecycle.setUp(self)
        self.base = self.root / BASE
        self.archive = common.DIST / f'a5-photo-enhance-0.4.0-{PROFILE}.tar.gz'

    def test_empty_catalog_import_and_photo_only_uninstall(self):
        self.device.change(install=common.PACKAGES)
        with tarfile.open(self.archive) as archive:
            self.assertFalse(any(path.lower().endswith(('.cube', '.a5lt')) for path in archive.getnames()))
        self.device.change(install=[self.archive])
        self.assertTrue((self.root / 'run/a5-2x/enabled').is_file())
        self.assertEqual((self.base / 'photo-lut.setting').read_text(), '0 60\n')
        source = common.REPO / 'capabilities/photo-enhance'
        internal, sd = self.root / 'internal', self.root / 'sd'
        directory = internal / 'LUT'
        directory.mkdir(parents=True)
        sd.mkdir()
        base = str(self.base)
        # Use the installed scanner and the actual serialized catalog reader.
        catalog = self.base / 'lut_catalog.py'
        command = [common.sys.executable, '-B', str(catalog), '--scan', '--allow-unmounted',
                   '--base', base, '--internal', str(internal), '--sd', str(sd)]
        subprocess.run(command, check=True, capture_output=True)
        self.assertEqual((self.base / 'lut-catalog.bin').stat().st_size, 24)
        self.lookup(source, 5, False, internal)
        cube = directory / 'Acceptance.cube'
        cube.write_text('TITLE "Acceptance"\nLUT_3D_SIZE 2\n' +
                        ''.join(f'{r} {g} {b}\n' for b in (0, 1) for g in (0, 1) for r in (0, 1)))
        subprocess.run(command, check=True, capture_output=True)
        self.lookup(source, 5, True, internal)
        self.device.change(remove=['photo-enhance'])
        self.assertEqual(set(read_state(self.root)), {'foundation', 'a5CLI'})
        self.assertFalse(any((self.root / name).exists() for name in PHOTO))
        self.assertTrue(cube.is_file() and (self.base / 'photo-lut.setting').is_file())
        self.assertFalse((self.root / 'run/a5-2x/enabled').exists())

    def lookup(self, source, asset, expected, internal):
        dylib = self.folder / f'check-{int(expected)}.dylib'
        root = source / 'standalone_2x'
        subprocess.run([os.environ.get('A5_ZIG', 'zig'), 'cc', '-shared', '-fPIC',
                        f'-DA5_HOME="{self.base}"', f'-DA5_CACHE="{internal}/.a5-luts/cache/"',
                        str(root / 'lut_catalog.c'), '-o', str(dylib)],
                        check=True, capture_output=True)
        library = ctypes.CDLL(str(dylib))
        library.a5_catalog_is_visible.argtypes = (ctypes.c_uint32,)
        self.assertEqual(bool(library.a5_catalog_is_visible(asset)), expected)
