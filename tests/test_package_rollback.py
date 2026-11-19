"""Rollback a package history while preserving unrelated changes and preferences."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import test_lifecycle as common
from file_transaction import File
from lifecycle import read_state, owners
from packages import BASE, PROFILE, STATE, build_archive, load_archive


class PackageRollbackTests(unittest.TestCase):
    def setUp(self):
        common.PackageLifecycle.setUp(self)
        self.device.change(install=common.PACKAGES)
        self.photo=common.DIST/f'a5-photo-enhance-0.4.1-{PROFILE}.tar.gz'
        self.dev=common.DIST/f'a5-devtools-ui-0.4.0-{PROFILE}.tar.gz'

    def test_undo_first_install_and_uninstall(self):
        self.device.change(install=[self.photo,self.dev])
        settings=self.root/BASE/'photo-lut.setting'
        settings.write_text('0 40\n')
        self.device.engineering(True)
        plan=self.device.rollback_plan(['photo-enhance'])
        self.assertEqual(set(plan['after']),{'foundation','a5CLI','devtools-ui'})
        self.device.change(rollback=['photo-enhance'],expected_history=plan['history'])
        self.assertEqual(settings.read_text(),'0 40\n')
        self.assertTrue(self.device.engineering())
        self.device.change(rollback=['photo-enhance'])
        self.assertIn('photo-enhance',read_state(self.root))
        self.device.change(remove=['devtools-ui'])
        self.device.change(rollback=['devtools-ui'])
        self.assertTrue(self.device.engineering())
        self.assertIn('photo-enhance',read_state(self.root))

    def test_update_rollback_retains_later_other_package_changes(self):
        _, payload=load_archive(self.photo)
        self.device.change(install=[self.photo])
        old_manifest=read_state(self.root)['photo-enhance']
        file=f'{BASE}/preview-detail.enabled'
        payload[file]=File(payload[file].data+b'# update test\n')
        update=self.folder/'update.tar.gz'
        build_archive(update,'photo-enhance','0.4.2',payload)
        self.device.change(install=[update])
        self.device.change(install=[self.dev])
        self.device.change(rollback=['photo-enhance'])
        self.assertEqual(read_state(self.root)['photo-enhance'],old_manifest)
        self.assertIn('devtools-ui',read_state(self.root))
        self.assertEqual((self.root/file).read_bytes(),load_archive(self.photo)[1][file].data)

    def test_dependency_and_tampered_snapshot_reject_without_mutation(self):
        before=(self.root/STATE).read_bytes()
        with self.assertRaisesRegex(ValueError,'requires Foundation'):
            self.device.rollback_plan(['foundation'])
        self.assertEqual((self.root/STATE).read_bytes(),before)
        self.device.change(install=[self.dev])
        plan=self.device.rollback_plan(['devtools-ui'])
        history=self.device.journals/plan['history']['devtools-ui']
        journal=json.loads((history/'state.json').read_text())
        index=next(i for i,r in enumerate(journal['files']) if r['name']==STATE)
        path=history/f'{index}.before'
        path.write_bytes(path.read_bytes()+b'bad')
        before=(self.root/STATE).read_bytes()
        with self.assertRaisesRegex(RuntimeError,'checksum differs'):
            self.device.change(rollback=['devtools-ui'])
        self.assertEqual((self.root/STATE).read_bytes(),before)
        self.assertFalse(self.device.pending.exists())

    def test_interrupted_rollback_restores_latest_generation(self):
        self.device.change(install=[self.photo])
        before={name:(self.root/name).read_bytes() for name in (*owners(read_state(self.root)),STATE)}
        code=("import sys,os;sys.path.insert(0,sys.argv[1]);from lifecycle import FixtureDevice;"
              "FixtureDevice(sys.argv[2]).change(rollback=['photo-enhance'],after_write=lambda _:os._exit(84))")
        crash=subprocess.run([sys.executable,'-B','-c',code,str(common.REPO/'foundation/host'),str(self.root)])
        self.assertEqual(crash.returncode,84)
        self.assertEqual(self.device.recover()['phase'],'rolled-back')
        self.assertEqual({name:(self.root/name).read_bytes() for name in before},before)
