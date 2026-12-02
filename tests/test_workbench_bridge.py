"""Verify the currently deployed photo stack's upgrade plan offline."""
import base64
import hashlib
from pathlib import Path
import sys
import unittest

import test_lifecycle as common
from packages import PROFILE, build_archive, load_archive
from lifecycle import read_state

sys.path.insert(0, str(common.REPO/'workbench'))
from package_bridge import Workbench


class WorkbenchPlanTests(unittest.TestCase):
    def setUp(self):
        common.PackageLifecycle.setUp(self)
        self.app=Workbench(common.DIST,self.folder/'imports',self.device)
        self.photo=common.DIST/f'a5-photo-enhance-0.4.1-{PROFILE}.tar.gz'
        self.devtools=common.DIST/f'a5-devtools-ui-0.4.0-{PROFILE}.tar.gz'

    def register(self, file):
        # Cryptographic checks live at the HTTP boundary and are covered by the browser test.
        self.app.import_archive(file,hashlib.sha256(file.read_bytes()).hexdigest(),
                                base64.b64encode(bytes(64)).decode())

    def test_deployed_photo_needs_companion_upgrade(self):
        _, default_files=load_archive(common.PACKAGES[0])
        _, photo_files=load_archive(self.photo)
        old_foundation=self.folder/'foundation-previous.tar.gz'
        old_photo=self.folder/'photo-previous.tar.gz'
        build_archive(old_foundation,'foundation','0.4.1',default_files)
        build_archive(old_photo,'photo-enhance','0.4.0',photo_files)
        self.device.change(install=[old_foundation,common.PACKAGES[1],old_photo])
        self.register(self.devtools)
        with self.assertRaisesRegex(ValueError,'Import photo-enhance 0.4.1'):
            self.app.plan('install',['devtools-ui'])
        self.register(self.photo)
        plan,_=self.app.plan('install',['devtools-ui'])
        self.assertEqual(plan['packages'], ['foundation','devtools-ui','photo-enhance'])
        self.app.apply({'action':'install','packages':['devtools-ui'],'token':plan['token']})
        self.assertEqual({k:v['version'] for k,v in read_state(self.root).items()},
                         {'foundation':'0.4.2','photo-enhance':'0.4.1','a5CLI':'0.4.0','devtools-ui':'0.4.0'})

    def test_stale_plan_is_rejected(self):
        self.register(self.photo)
        plan,_=self.app.plan('install',['photo-enhance'])
        self.device.change(install=common.PACKAGES)
        with self.assertRaisesRegex(RuntimeError,'Package plan changed'):
            self.app.apply({'action':'install','packages':['photo-enhance'],'token':plan['token']})
        self.assertEqual(set(read_state(self.root)),{'foundation','a5CLI'})
