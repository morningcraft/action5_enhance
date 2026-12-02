"""Signed preview-only authority and scoped worker/broker leases, all host fixtures."""
import copy
import ctypes as C
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

import test_sd4_bridge as base
from test_native_runtime import CRYPTO,put
from test_capability_sdk import host_compiler
ROOT=base.ROOT
for path in ('tools','foundation/runtime','foundation/sdk'):sys.path.insert(0,str(ROOT/path))
from candidate_policy import make_target_config,make_phase_b_policy
from capability_manifest import canonical,decode,pack,REGISTRY
from preview_session import approve,verify_authority,PreviewTestSession,PIN,HINT,SOCKET


def digest(raw):return hashlib.sha256(raw).hexdigest()

class PreviewSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):base.SD4BridgeTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):base.SD4BridgeTests.tearDownClass.__func__(cls)
    setUp=base.SD4BridgeTests.setUp
    tearDown=base.SD4BridgeTests.tearDown
    signed_project=base.SD4BridgeTests.signed_project
    client=base.SD4BridgeTests.client

    def evidence(self,version="1.1.0-target.5"):
        self.host.prepare_host()
        # A distinct test authority is pinned only in this synthetic Foundation.
        key=self.public.read_bytes();put(self.root/PIN,key,0o644)
        state_path=self.root/'data/local/a5-2x/active-packages.json';state=decode(state_path.read_bytes())
        for row in state['packages']['foundation']['files']:
            if row['path']==PIN:row['sha256']=digest(key)
        put(state_path,canonical(state))
        source=ROOT/'examples/example-preview-marker';project=self.folder/'marker';(project/'build').mkdir(parents=True)
        put(project/'capability.json',(source/'capability.json').read_bytes())
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(source/'src/preview_marker.c'),'-o',str(project/'build/liba5_cap_preview_marker.so')],check=True,capture_output=True)
        archive,signature,_=self.signed_project(project)
        target=make_target_config(version,'ac204-b4deabe-5.15.123-ab602')
        policy=make_phase_b_policy(target['version'],target['profile'],digest(archive.read_bytes()))
        from capability_crypto import SPKI,public_key
        release={**target,'workbench':target['version'],'signing':'project-release-ed25519','phase_b_policy':policy,'public_key_spki_sha256':digest(SPKI+public_key(key)),'native_package':{'sha256':digest(archive.read_bytes())}}
        build={'profile':target['profile'],'protocol':2,'target_test_policy':target,'phase_b_policy':policy}
        return release,policy,build,archive.read_bytes(),signature.read_bytes(),key

    def signatures(self,release,policy,build):
        output=[]
        for i,doc in enumerate((release,policy,build)):
            raw=canonical(doc);file=self.folder/f'authority-{i}.json';sig=file.with_suffix('.sig');put(file,raw)
            if sig.exists():sig.unlink()
            subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(file),str(self.private),str(sig)],check=True,capture_output=True)
            output.extend((raw,sig.read_bytes()))
        return output

    def approval(self,evidence,lease=30):
        release,policy,build,archive,signature,key=evidence;args=self.signatures(release,policy,build)
        boot=decode((self.root/'.a5-native-fixture.json').read_bytes())['boot'];now=int(time.time())
        operator={'schema':1,'phase':'B-adapter-acceptance','profile':policy['profile'],'camera_id':'A1B2C3D4','policy_sha256':digest(args[2]),'boot':boot,'nonce':'a'*32,'issued_at':now,'expires_at':now+lease,'operator_confirmed':True}
        return approve(self.root,*args,archive,signature,operator,crypto_library=CRYPTO)

    def test_target_six_signed_authority_preserves_exact_off_cohort(self):
        evidence=self.evidence('1.1.0-target.6')
        self.assertEqual(evidence[1]['version'],'1.1.0-target.6')
        self.assertEqual(evidence[1]['default_state'],'off')
        approval=self.approval(evidence);session=PreviewTestSession(self.root,approval,crypto_library=CRYPTO)
        try:
            session.start()
            self.assertEqual(dict(approval.cohort),{'foundation':'0.5.3','a5CLI':'0.5.2','photo-enhance':'0.5.2','devtools-ui':'0.5.2'})
        finally:session.close()

    def test_valid_scoped_preview_session_and_no_other_slot(self):
        evidence=self.evidence();baseline=(self.root/'data/local/a5-2x/foundation/native-adapters.json').read_bytes()
        approval=self.approval(evidence);session=PreviewTestSession(self.root,approval,crypto_library=CRYPTO)
        try:
            state=session.start();self.assertTrue(state['preview_only']);self.assertTrue((self.root/HINT).exists())
            original=bytes([17,18,19,255]*16)
            answer=session.manager.dispatch('preview-frame',{'data':original,'width':4,'height':4,'pixel_format':2})
            self.assertTrue(answer['applied']);self.assertEqual(answer['value'][:4],b'\0\xff\xff\xff');self.assertEqual(original[:4],bytes([17,18,19,255]))
            for slot,request in (('device-command',{'name':'power-off','input':{}}),('gui-page',{}),('photo-geometry',{'width':4,'height':4,'mode':0}),('jpeg-return',{'data':b'bad','width':4,'height':4})):
                self.assertTrue(session.manager.dispatch(slot,request)['fallback'])
            from unittest.mock import patch
            with self.assertRaises(RuntimeError):self.four.change(remove=list(self.four.profile.get('packages',{})) or ['foundation','a5CLI','photo-enhance','devtools-ui'])
            self.assertFalse((self.root/REGISTRY).exists());self.assertEqual((self.root/'data/local/a5-2x/foundation/native-adapters.json').read_bytes(),baseline)
        finally:session.close()
        self.assertFalse((self.root/HINT).exists());self.assertFalse((self.root/SOCKET).exists())

    def test_real_bridge_accepts_only_typed_boot_bound_preview_lease(self):
        import json
        evidence=self.evidence();approval=self.approval(evidence);session=PreviewTestSession(self.root,approval,crypto_library=CRYPTO)
        session.start();bootfile=self.root/'boot-id';put(bootfile,approval.boot.encode())
        path=self.root/'preview-bridge.dylib'
        args=[*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),'-I',str(ROOT/'capabilities/photo-enhance/yuv_photo_runtime'),'-DA5_SDK_HINT='+json.dumps(str(self.root/HINT)),'-DA5_SDK_BOOT_FILE='+json.dumps(str(bootfile)),'-DA5_SDK_LIBRARY='+json.dumps(str(self.__class__.client_library)),'-DA5_SDK_SOCKET='+json.dumps(str(self.root/SOCKET)),str(ROOT/'capabilities/photo-enhance/standalone_2x/sdk_bridge.c'),str(ROOT/'capabilities/photo-enhance/yuv_photo_runtime/jpeg_packet.c'),'-pthread','-o',str(path)]
        subprocess.run(args,check=True,capture_output=True)
        lib=C.CDLL(str(path));self.assertEqual(lib.a5_sdk_control_rebind(),0,((self.root/HINT).read_bytes(),bootfile.read_bytes(),session.manager.status()));lib.a5_sdk_display_copy.argtypes=[C.POINTER(C.c_ubyte),C.c_size_t,C.c_uint,C.c_uint,C.c_uint]
        source=bytes([17,18,19,255]*16);display=(C.c_ubyte*64).from_buffer_copy(source)
        lib.a5_sdk_display_copy(display,64,4,4,0);self.assertEqual(bytes(display[:4]),b'\0\xff\xff\xff')
        lib.a5_sdk_jpeg_packet.argtypes=[C.c_void_p,C.c_void_p];lib.a5_sdk_jpeg_packet.restype=C.c_void_p
        self.assertEqual(lib.a5_sdk_jpeg_packet(None,0x1234),0x1234)
        # Writing the historical bare CLI hint cannot activate the new package.
        session.close();put(self.root/HINT,b'1\n');path2=self.root/'bare-hint-bridge.dylib';args[-1]=str(path2);subprocess.run(args,check=True,capture_output=True)
        bare=C.CDLL(str(path2));bare.a5_sdk_display_copy.argtypes=lib.a5_sdk_display_copy.argtypes
        original=(C.c_ubyte*64).from_buffer_copy(source);bare.a5_sdk_display_copy(original,64,4,4,0);self.assertEqual(bytes(original),source)
        (self.root/HINT).unlink();lib.a5_sdk_control_detach()

    def test_expiry_and_unconfirmed_session_fail_closed(self):
        evidence=self.evidence();approval=self.approval(evidence,lease=2);session=PreviewTestSession(self.root,approval,crypto_library=CRYPTO)
        session.start();time.sleep(2.1)
        self.assertFalse((self.root/HINT).exists());self.assertTrue(session.manager.dispatch('preview-frame',{})['fallback']);session.close()
        from dataclasses import replace
        with self.assertRaises(ValueError):PreviewTestSession(self.root,replace(approval,boot='other')).start()

    def test_start_rechecks_signed_cohort_and_exact_production_off_before_worker(self):
        evidence=self.evidence();approval=self.approval(evidence)
        state_path=self.root/'data/local/a5-2x/active-packages.json';health_path=self.root/'run/a5-2x/foundation-status.json'
        policy_path=self.root/'data/local/a5-2x/foundation/native-adapters.json'
        original_state=state_path.read_bytes();original_health=health_path.read_bytes();original_policy=policy_path.read_bytes()
        mutations=('cohort','true','zero')
        try:
            for mutation in mutations:
                state=decode(original_state);policy=decode(original_policy)
                if mutation=='cohort':state['packages']['foundation']['version']='0.5.2'
                elif mutation=='true':policy['enabled']=True
                else:policy['enabled']=0
                health={'protocol':2,'ready':True,'packages':{name:row['version'] for name,row in state['packages'].items()}}
                put(state_path,canonical(state));put(health_path,canonical(health));put(policy_path,canonical(policy))
                session=PreviewTestSession(self.root,approval,crypto_library=CRYPTO)
                with self.subTest(mutation=mutation),self.assertRaises(ValueError):session.start()
                self.assertFalse(session.manager.executors);self.assertIsNone(session.lock_fd)
                self.assertFalse((self.root/HINT).exists());self.assertFalse((self.root/SOCKET).exists())
                put(state_path,original_state);put(health_path,original_health);put(policy_path,original_policy)
        finally:
            put(state_path,original_state);put(health_path,original_health);put(policy_path,original_policy)

    def test_adopted_lifecycle_lock_starts_and_blocks_parallel_transaction(self):
        evidence=self.evidence();approval=self.approval(evidence)
        journal=self.root/'.transactions';journal.mkdir(mode=0o700,exist_ok=True);journal.chmod(0o700)
        lock=journal/'.lifecycle.lock';fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        session=PreviewTestSession(self.root,approval,crypto_library=CRYPTO)
        try:
            session.adopt_lock(fd);fd=None  # Ownership moved to the session.
            session.start();parallel=os.open(lock,os.O_RDWR|os.O_NOFOLLOW)
            try:
                with self.assertRaises(BlockingIOError):fcntl.flock(parallel,fcntl.LOCK_EX|fcntl.LOCK_NB)
            finally:os.close(parallel)
        finally:
            session.close()
            if fd is not None:os.close(fd)

    def test_signed_policy_negatives_and_marker_mismatch(self):
        original=self.evidence()
        for name in ('ordinary','wrong-channel','wrong-phase','multiple','hardware','publishable','phase-a','marker'):
            release,policy,build,archive,signature,key=copy.deepcopy(original)
            if name=='ordinary':release['channel']='local-candidate'
            elif name=='wrong-channel':policy['channel']='local-target-test'
            elif name=='wrong-phase':policy['phase']='A-four-package-migration'
            elif name=='multiple':policy['adapters'].append('jpeg-return')
            elif name=='hardware':policy['hardware_validated']=True
            elif name=='publishable':policy['publishable']=True
            elif name=='phase-a':policy=make_target_config('1.1.0-target.5',release['profile'])
            else:build['phase_b_policy']=dict(policy,package={'id':'other','version':'0.1.0','archive_sha256':'0'*64})
            args=self.signatures(release,policy,build)
            with self.subTest(name=name),self.assertRaises((ValueError,RuntimeError)):
                verify_authority(*args,key,CRYPTO)
        release,policy,build,archive,signature,key=original;args=self.signatures(release,policy,build);args[3]=bytes(64)
        with self.assertRaises(ValueError):verify_authority(*args,key,CRYPTO)

if __name__=='__main__':unittest.main()
