"""Compile and run the shared GUI gate; exercise all package combinations."""
from itertools import combinations
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import test_lifecycle as common
from lifecycle import create_fixture, read_state
from packages import PROFILE, DEVTOOLS_SETTING


class DeveloperPackageTests(unittest.TestCase):
    def test_eight_supported_combinations(self):
        with tempfile.TemporaryDirectory(prefix='a5-combos-') as folder:
            parent=Path(folder)
            labels=('a5CLI','photo-enhance','devtools-ui')
            for count in range(4):
                for optional in combinations(labels,count):
                    with self.subTest(optional=optional):
                        chosen=('foundation', *optional)
                        versions={'foundation':'0.4.2','a5CLI':'0.4.0',
                                  'photo-enhance':'0.4.1','devtools-ui':'0.4.0'}
                        files=[common.DIST/f'{p}-{versions[key]}-{PROFILE}.tar.gz'
                               for key in chosen for p in (key if key=='a5CLI' else 'a5-'+key,)]
                        device=create_fixture(parent/'-'.join(chosen))
                        device.change(install=files)
                        self.assertEqual(set(read_state(device.root)),set(chosen))
                        flag=device.root/'run/a5-2x/devtools-ui.enabled'
                        self.assertEqual(flag.exists(),'devtools-ui' in optional)
                        if 'devtools-ui' in optional:
                            self.assertFalse(device.engineering())
                            device.engineering(True)
                            device.change(remove=['devtools-ui'])
                            self.assertFalse(flag.exists())
                            self.assertEqual((device.root/DEVTOOLS_SETTING).read_bytes(),b'1\n')
                            self.assertEqual(set(read_state(device.root)),set(chosen)-{'devtools-ui'})
                        device.change(remove=list(read_state(device.root)))
                        self.assertFalse(list((device.root/'run/a5-2x').iterdir()))

    def test_real_gate_factory_and_dropdown_are_independent(self):
        source=common.REPO
        runtime=source/'foundation/runtime'
        with tempfile.TemporaryDirectory(prefix='a5-engineering-') as folder:
            root=Path(folder)
            setting=root/'visible'
            plugin=root/'controls.dylib'
            binary=root/'fixture'
            zig=os.environ.get('A5_ZIG','zig')
            includes=['-I',str(runtime)]
            subprocess.run([zig,'cc','-shared','-fPIC',*includes,
                            f'-DA5_DEVTOOLS_SETTING="{setting}"',
                            str(source/'capabilities/devtools-ui/engineering_controls.c'),'-o',str(plugin)],check=True)
            subprocess.run([zig,'cc','-rdynamic',*includes,f'-DA5_DEVTOOLS_LIBRARY="{plugin}"',
                            str(runtime/'engineering_gate.c'),str(source/'tests/engineering_fixture.c'),'-o',str(binary)],check=True)
            for available in ('0','1'):
                setting.unlink(missing_ok=True)
                subprocess.run([str(binary),available,str(setting)],check=True,
                               env={**os.environ,'A5_DEVTOOLS_UI':available})
