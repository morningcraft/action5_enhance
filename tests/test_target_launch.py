"""Target-test confirmation and Phase A HTTP gates; no device tool is called."""
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock
from urllib.request import Request,urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1]
for name in ('workbench','tools','foundation/host'):sys.path.insert(0,str(ROOT/name))
from target_gate import CONFIRMATION,COHORT,LEGACY,validate_receipt
from target_test import operator_flow
from candidate_policy import make_target_config
from lifecycle import create_fixture
from packages import PROFILE,STATE
import test_lifecycle as common


def info(camera='A1B2C3D4'):
    return {'camera_id':camera,'profile':PROFILE,'root_adb':True,'installed':LEGACY,
            'pending':False,'native_registered':0,'native_service_present':False,'adapters_enabled':False}

class OperatorFlowTests(unittest.TestCase):
    def test_no_or_invalid_confirmation_has_no_device_read(self):
        for answers in ([''],['NO'],[CONFIRMATION,'invalid']):
            reader=Mock(side_effect=AssertionError('device access is forbidden'))
            values=iter(answers);self.assertIsNone(operator_flow(lambda _:next(values),lambda _:None,reader));reader.assert_not_called()
    def test_device_read_only_after_scope_confirmation_and_never_auto_apply(self):
        values=iter([CONFIRMATION,'a1b2c3d4','A1B2C3D4']);reader=Mock(side_effect=info)
        result=operator_flow(lambda _:next(values),lambda _:None,reader)
        self.assertEqual(result[0],'A1B2C3D4');reader.assert_called_once_with('A1B2C3D4')
        values=iter([CONFIRMATION,'A1B2C3D4','CANCEL']);self.assertIsNone(operator_flow(lambda _:next(values),lambda _:None,reader))
    def test_unsafe_target_data_cannot_enter_camera_mode(self):
        for field,value in (('root_adb',False),('pending',True),('native_registered',1),('native_service_present',True),('adapters_enabled',True),('profile','other')):
            values=iter([CONFIRMATION,'A1B2C3D4','A1B2C3D4'])
            with self.subTest(field=field),self.assertRaises(ValueError):operator_flow(lambda _:next(values),lambda _:None,lambda _:dict(info(),**{field:value}))
    def test_confirmation_file_is_bound_to_mode_camera_parent_and_age(self):
        with tempfile.TemporaryDirectory() as work:
            file=Path(work)/'receipt.json';doc={'schema':1,'phase':'A-four-package-migration','camera_id':'A1B2C3D4','config_sha256':'f'*64,'confirmation':CONFIRMATION,'backup_confirmed':True,'launcher_pid':123,'created_at':100,'nonce':'a'*32,'device':info()}
            file.write_text(json.dumps(doc));file.chmod(0o600)
            self.assertEqual(validate_receipt(file,'f'*64,'A1B2C3D4',123,now=101),doc)
            for camera,parent,now in (('00000000',123,101),('A1B2C3D4',124,101),('A1B2C3D4',123,221)):
                with self.assertRaises(ValueError):validate_receipt(file,'f'*64,camera,parent,now=now)
            file.chmod(0o644)
            with self.assertRaises(ValueError):validate_receipt(file,'f'*64,'A1B2C3D4',123,now=101)


class TargetServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work=tempfile.TemporaryDirectory(prefix='a5-target-gate-',dir='/tmp');cls.base=Path(cls.work.name).resolve()
        cls.host=cls.base/'host';cls.host.mkdir();cls.private=cls.base/'test-private.pem';cls.public=cls.host/'workbench/release-public.pem';cls.public.parent.mkdir(parents=True)
        subprocess.run(['node','-e',"const c=require('crypto'),f=require('fs'),k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600});f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));",str(cls.private),str(cls.public)],check=True)
        names=['workbench/local-server.mjs','workbench/package_bridge.py','workbench/device_host.py','workbench/target_test.py','workbench/storage_gate.py','workbench/target_gate.py','tools/candidate_policy.py','tools/adb_transport.py','foundation/runtime/profile.json']
        names+=['workbench/web/'+n for n in ('app.js','index.html','style.css')]
        names += [str(p.relative_to(ROOT)) for p in (ROOT/'foundation/host').glob('*.py')]
        names += [str(p.relative_to(ROOT)) for p in (ROOT/'foundation/sdk').glob('*.py')]
        names += [str(p.relative_to(ROOT)) for p in (ROOT/'foundation/runtime').glob('capability_*.py')]
        for name in names:
            dest=cls.host/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
        cls.config=make_target_config('1.1.0-target.1',PROFILE)
        (cls.host/'workbench/target-test.json').write_text(json.dumps(cls.config))
        cls.sign(cls.host/'workbench/target-test.json')
        cls.bundles=cls.host/'dist/workbench-acceptance';cls.bundles.mkdir(parents=True)
        new=ROOT/'dist/sdk-sd4'
        cls.new=sorted(new.glob('*.tar.gz'))
        build=json.loads((new/'build.json').read_text());build['artifacts']={name:sha for name,sha in build['artifacts'].items() if name.startswith(('a5-foundation-','a5CLI-'))};build['target_test_policy']=cls.config
        for name in build['artifacts']:shutil.copyfile(new/name,cls.bundles/name);cls.sign(cls.bundles/name)
        (cls.bundles/'build.json').write_text(json.dumps(build));cls.sign(cls.bundles/'build.json')
        # This executable stub only exits; it cannot enumerate USB or write a target.
        (cls.host/'workbench/Start-Offline.command').write_text('#!/bin/sh\nexit 0\n')

    @classmethod
    def sign(cls,file):
        subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(file),str(cls.private),str(file)+'.sig'],check=True,capture_output=True)
    @classmethod
    def tearDownClass(cls):cls.work.cleanup()

    def test_camera_entry_eof_and_server_missing_receipt_exit_without_device(self):
        result=subprocess.run([sys.executable,'-I','-B',str(self.host/'workbench/target_test.py')],input='',capture_output=True,text=True,timeout=8)
        self.assertEqual(result.returncode,2,result.stderr);self.assertIn('已取消',result.stdout)
        outcome=subprocess.run(['node',str(self.host/'workbench/local-server.mjs'),'--camera','A1B2C3D4','--imports',str(self.base/'unused-imports')],capture_output=True,text=True,timeout=8)
        self.assertNotEqual(outcome.returncode,0);self.assertIn('operator confirmation',outcome.stderr)
        self.assertFalse((self.base/'unused-imports').exists())
        direct=subprocess.run([sys.executable,'-B',str(self.host/'workbench/package_bridge.py'),'--camera','A1B2C3D4','--bundles',str(self.bundles),'--imports',str(self.base/'direct-unused'),'state'],capture_output=True,text=True,timeout=8)
        self.assertNotEqual(direct.returncode,0);self.assertIn('operator confirmation',direct.stdout);self.assertFalse((self.base/'direct-unused').exists())

    def test_missing_signed_config_cannot_downgrade_to_ordinary_mode(self):
        file=self.host/'workbench/target-test.json';backup=file.read_bytes();file.unlink()
        try:
            outcome=subprocess.run(['node',str(self.host/'workbench/local-server.mjs'),'--camera','A1B2C3D4'],capture_output=True,text=True,timeout=8)
            self.assertNotEqual(outcome.returncode,0);self.assertIn('config is missing',outcome.stderr)
            direct=subprocess.run([sys.executable,'-B',str(self.host/'workbench/package_bridge.py'),'--camera','A1B2C3D4','--bundles',str(self.bundles),'--imports',str(self.base/'downgrade-unused'),'state'],capture_output=True,text=True,timeout=8)
            self.assertNotEqual(direct.returncode,0);self.assertIn('refusing mode downgrade',direct.stdout)
        finally:file.write_bytes(backup)

    def test_fixture_phase_a_full_cohort_and_forbidden_routes(self):
        with tempfile.TemporaryDirectory(prefix='a5-target-api-',dir='/tmp') as temp:
            folder=Path(temp).resolve();device=create_fixture(folder/'d');device.change(install=sorted(common.DIST.glob('*.tar.gz')))
            before=(device.root/STATE).read_bytes()
            server=subprocess.Popen(['node',str(self.host/'workbench/local-server.mjs'),'--fixture',str(device.root),'--imports',str(folder/'imports')],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                url=server.stdout.readline().strip();self.assertTrue(url.startswith('http://127.0.0.1:'),server.stderr.read() if server.poll() is not None else 'no endpoint')
                page=urlopen(url).read().decode();import re
                token=re.search('name="a5-session" content="([^"]+)"',page)[1]
                def request(action,data=None,extra=None):
                    headers={'x-a5-session':token};body=None
                    if data is not None:body=json.dumps(data).encode();headers['content-type']='application/json'
                    if extra:body,additional=extra;headers.update(additional)
                    req=Request(url+'api/'+action,data=body,headers=headers,method='POST' if body is not None or action=='recover' else 'GET')
                    try:
                        with urlopen(req,timeout=20) as result:return result.status,json.load(result)
                    except HTTPError as error:
                        try:return error.code,json.load(error)
                        finally:error.close()
                code,state=request('state');self.assertEqual(code,200);self.assertFalse(state['targetTest']['publishable'])
                for action,data in (('engineering',{'enabled':True}),('native-log',{'id':'sdk-any'}),('prepare/identify',{}),('plan',{'action':'install','packages':['foundation']}),('plan',{'action':'uninstall','packages':list(COHORT)})):
                    self.assertEqual(request(action,data)[0],400,(action,data))
                for archive in self.new:
                    if archive.name.startswith(('a5-foundation-','a5CLI-')):continue
                    signature=folder/(archive.name+'.sig');subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(archive),str(self.private),str(signature)],check=True,capture_output=True)
                    imported=request('import',extra=(archive.read_bytes(),{'content-type':'application/octet-stream','x-a5-signature':base64.b64encode(signature.read_bytes()).decode()}))
                    self.assertEqual(imported[0],200,imported)
                self.assertEqual((device.root/STATE).read_bytes(),before)
                code,plan=request('plan',{'action':'install','packages':list(COHORT)});self.assertEqual(code,200,plan);self.assertEqual(plan['after'],COHORT)
                code,result=request('apply',{'action':'install','packages':list(COHORT),'token':plan['token']});self.assertEqual(code,200,result)
                code,plan=request('plan',{'action':'rollback','packages':list(COHORT)});self.assertEqual(code,200,plan);self.assertEqual(plan['after'],LEGACY)
                self.assertEqual(request('apply',{'action':'rollback','packages':list(COHORT),'token':plan['token']})[0],200)
                self.assertEqual((device.root/STATE).read_bytes(),before)
            finally:
                server.terminate();server.wait(timeout=8);server.stdout.close();server.stderr.close()
