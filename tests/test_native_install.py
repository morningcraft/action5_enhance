"""SD3: signed archives, persistent workers and durable independent transactions."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import test_lifecycle as common
import test_native_runtime as support
from test_native_runtime import CRYPTO, put
from test_capability_sdk import host_compiler

ROOT=common.REPO
for name in ('foundation/sdk','foundation/runtime','workbench'):sys.path.insert(0,str(ROOT/name))
from capability_manifest import BASE,REGISTRY,canonical,pack
from native_device import NativeDevice,TRUST
from package_bridge import Workbench
from packages import PROFILE,STATE,build_archive,load_archive


class NativeInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.NativeRuntimeTests.setUpClass.__func__(cls)
        zig=os.environ.get('A5_ZIG') or shutil.which('zig')
        if not zig:raise unittest.SkipTest('Zig required for Foundation0.5 package reconstruction')
        cls.bundles=cls.base/'foundation05'
        subprocess.run([sys.executable,'-B',str(ROOT/'tools/build.py'),'--zig',zig,'--output',str(cls.bundles)],check=True,capture_output=True)
        cls.archives=sorted(cls.bundles.glob('*.tar.gz'))

    @classmethod
    def tearDownClass(cls):support.NativeRuntimeTests.tearDownClass.__func__(cls)

    def setUp(self):
        self.work=tempfile.TemporaryDirectory(prefix='a5-sd3-',dir='/tmp');self.folder=Path(self.work.name).resolve()
        self.four=common.create_fixture(self.folder/'d');self.root=self.four.root
        self.four.change(install=self.archives)
        self.host=NativeDevice(self.root,host_fixture=True,host_policy=self.policy,crypto_library=CRYPTO,owner=os.getpid())
        self.before=(self.root/STATE).read_bytes();self.boot=(self.root/'run/a5-2x/foundation-status.json').read_bytes()
        self.media=self.root/'mnt/media_rw/emulated/DCIM/user.jpg';put(self.media,b'personal fixture',0o644)
        self.user=self.root/'data/local/a5-2x/user-selection.json';put(self.user,b'{"lut":"keep"}')

    def tearDown(self):
        try:self.host.controller.shutdown()
        finally:self.work.cleanup()

    compile=support.NativeRuntimeTests.compile

    def package(self,version='0.1.0',body=None):
        lib=self.example if body is None else self.compile(body)
        if version!='0.1.0':
            source=(ROOT/'foundation/sdk/templates/native-capability/src/example_slot.c').read_text().replace('"0.1.0"',json.dumps(version))
            file=self.root/'version.c';file.write_text(source);lib=self.root/'version.so'
            subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(file),'-o',str(lib)],check=True,capture_output=True)
        project=self.folder/('project-'+version);(project/'build').mkdir(parents=True,exist_ok=True)
        put(project/'build/liba5_cap_example.so',lib.read_bytes(),0o644)
        put(project/'capability.json',canonical({'id':'sdk-example-geometry','version':version,'kind':'native-capability','api':'a5-capability-sdk/v1','abi':1,'slots':['photo-geometry'],'library':'liba5_cap_example.so','entry':'src/example_slot.c'}))
        archive=project/'package.tar.gz';doc=pack(project,archive,fixture=True);signature=project/'package.sig'
        subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(archive),str(self.private),str(signature)],check=True,capture_output=True)
        return archive,signature,self.public

    def install(self,files=None):return self.host.change('install','sdk-example-geometry',*(files or self.package()))

    def preserved(self):
        self.assertEqual((self.root/STATE).read_bytes(),self.before);self.assertEqual((self.root/'run/a5-2x/foundation-status.json').read_bytes(),self.boot)
        self.assertEqual(self.media.read_bytes(),b'personal fixture');self.assertEqual(self.user.read_bytes(),b'{"lut":"keep"}')
        active=json.loads(self.before)['packages'];self.assertEqual(set(active),{'foundation','a5CLI','photo-enhance','devtools-ui'})

    def test_signed_install_persistent_start_and_independent_uninstall(self):
        result=self.install();self.assertEqual(result['phase'],'committed')
        state=self.host.status();self.assertTrue(state['runtime']['running']);self.assertTrue(state['runtime']['packages']['sdk-example-geometry']['loaded'])
        self.assertEqual(state['installed'],{'sdk-example-geometry':'0.1.0'})
        # A new bridge instance sees the same resident process, not a saved success receipt.
        again=NativeDevice(self.root,host_fixture=True).status();self.assertEqual(again['runtime']['pid'],state['runtime']['pid'])
        self.host.change('uninstall','sdk-example-geometry');self.assertFalse((self.root/BASE/'sdk-example-geometry/liba5_cap_example.so').exists())
        self.assertEqual(self.host.status()['runtime']['packages'],{});self.preserved()

    def test_update_and_package_rollback_restore_verified_archives(self):
        self.install();previous=json.loads((self.root/REGISTRY).read_bytes())
        self.install(self.package('0.2.0'));self.assertEqual(self.host.status()['installed']['sdk-example-geometry'],'0.2.0')
        self.host.change('rollback','sdk-example-geometry');self.assertEqual(json.loads((self.root/REGISTRY).read_bytes()),previous)
        self.assertTrue(self.host.status()['runtime']['packages']['sdk-example-geometry']['loaded']);self.preserved()

    def test_runtime_load_failure_rolls_back_all_files(self):
        files=self.package(body='return 0;')
        # An ABI mismatch is detected only in the isolated worker, after file apply.
        raw=files[0].parent/'build/liba5_cap_example.so'
        # Compile an info ABI2 variant, then re-pack/sign it.
        lib=support.NativeRuntimeTests.compile(self,'return 0;',info_abi=2);raw.write_bytes(lib.read_bytes())
        files[0].unlink();pack(files[0].parent,files[0],fixture=True)
        files[1].unlink()
        subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(files[0]),str(self.private),str(files[1])],check=True,capture_output=True)
        with self.assertRaisesRegex(RuntimeError,'activation rejected'):self.install(files)
        self.assertEqual(self.host.status()['installed'],{});self.assertFalse(self.host.pending.exists());self.preserved()

    def interrupted(self,action,files=()):
        code='''import os,sys
from pathlib import Path
for f in ('foundation/sdk','foundation/host','foundation/runtime'):sys.path.insert(0,str(Path(sys.argv[1])/f))
from native_device import NativeDevice
h=NativeDevice(sys.argv[2],host_fixture=True,host_policy=sys.argv[3],crypto_library=sys.argv[4],owner=int(sys.argv[5]))
def fail(i):
 if i==2:os._exit(77)
h.change(sys.argv[6],'sdk-example-geometry',*sys.argv[7:],after_write=fail)
'''
        run=subprocess.run([sys.executable,'-B','-c',code,str(ROOT),str(self.root),str(self.policy),CRYPTO or '',str(os.getpid()),action,*map(str,files)],capture_output=True)
        self.assertEqual(run.returncode,77,run.stderr.decode());self.assertTrue(self.host.pending.exists())
        self.assertEqual(self.host.recover()['phase'],'rolled-back');self.assertFalse(self.host.pending.exists())

    def test_process_interrupted_first_install_recovers_stock(self):
        self.interrupted('install',self.package());self.assertEqual(self.host.status()['installed'],{});self.preserved()

    def test_process_interrupted_uninstall_restores_live_package(self):
        self.install();before=(self.root/REGISTRY).read_bytes();self.interrupted('uninstall')
        self.assertEqual((self.root/REGISTRY).read_bytes(),before);self.assertTrue(self.host.status()['runtime']['packages']['sdk-example-geometry']['loaded']);self.preserved()

    def test_trust_registration_retention_and_explicit_audited_removal(self):
        self.install();keys=self.host.status()['trust'];self.assertEqual(len(keys),1)
        key=keys[0]['sha256']
        with self.assertRaisesRegex(ValueError,'still used'):self.host.remove_trust(key)
        self.host.change('uninstall','sdk-example-geometry');self.assertTrue((self.root/TRUST/(key+'.pem')).exists())
        result=self.host.remove_trust(key);self.assertEqual(result['phase'],'committed');self.assertFalse((self.root/TRUST/(key+'.pem')).exists());self.preserved()

    def test_tampered_signature_is_rejected_before_registration(self):
        files=self.package();files[1].write_bytes(bytes(64))
        with self.assertRaises(ValueError):self.install(files)
        self.assertFalse((self.root/REGISTRY).exists());self.assertFalse((self.root/TRUST).exists());self.preserved()

    def test_unregistered_file_is_never_overwritten(self):
        files=self.package();collision=self.root/BASE/'sdk-example-geometry/liba5_cap_example.so';put(collision,b'unowned',0o644)
        with self.assertRaisesRegex(ValueError,'unregistered'):self.install(files)
        self.assertEqual(collision.read_bytes(),b'unowned');self.assertFalse((self.root/REGISTRY).exists());self.preserved()

    def test_idle_and_pending_gates_precede_apply(self):
        files=self.package();marker=self.root/'.a5-fixture.json';original=marker.read_bytes();doc=json.loads(original);doc['maintenance']='busy';put(marker,canonical(doc))
        with self.assertRaisesRegex(RuntimeError,'idle'):self.install(files)
        put(marker,original);self.four.pending.mkdir()
        with self.assertRaisesRegex(RuntimeError,'four-package transaction'):self.install(files)
        self.four.pending.rmdir();self.preserved()

    def test_native_prevents_foundation_downgrade_or_removal(self):
        self.install()
        with self.assertRaisesRegex(ValueError,'native capabilities'):self.four.change(remove=['foundation','a5CLI','photo-enhance','devtools-ui'])
        legacy=sorted(common.DIST.glob('*.tar.gz'))
        with self.assertRaisesRegex(ValueError,'native capabilities'):self.four.change(install=legacy)
        self.preserved()

    def test_workbench_import_plan_apply_rollback_and_negative_gates(self):
        files=self.package();app=Workbench(self.bundles,self.folder/'imports',self.four,trusted_keys=[self.public],host_fixture=True,host_policy=self.policy)
        result=app.import_archive(files[0],hashlib.sha256(files[0].read_bytes()).hexdigest(),base64.b64encode(files[1].read_bytes()).decode())
        self.assertEqual(result['sdk']['abi'],1);plan,_=app.plan('install',[result['id']]);self.assertEqual(plan['domain'],'native');self.assertEqual(len(plan['registerTrust']),1)
        with self.assertRaises(ValueError):app.plan('install',['foundation',result['id']])
        app.apply({'action':'install','packages':[result['id']],'token':plan['token']})
        self.assertTrue(app.native_state()['runtime']['packages'][result['id']]['loaded'])
        rollback,_=app.plan('rollback',[result['id']]);app.apply({'action':'rollback','packages':[result['id']],'token':rollback['token']})
        self.assertEqual(app.native_state()['installed'],{});self.preserved()

    def test_stale_native_plan_is_rejected(self):
        files=self.package();plan,_=self.host.plan('install','sdk-example-geometry',*files)
        self.install(files)
        with self.assertRaisesRegex(RuntimeError,'plan changed'):self.host.change('install','sdk-example-geometry',*files,token=plan['token'])
        self.preserved()

    def test_first_install_rollback_withdraws_new_trust_anchor(self):
        self.install();self.assertEqual(len(self.host.status()['trust']),1)
        self.host.change('rollback','sdk-example-geometry')
        self.assertEqual(self.host.status()['installed'],{});self.assertEqual(self.host.status()['trust'],[]);self.preserved()

    def test_key_rotation_rollback_restores_exact_prior_anchors(self):
        self.install();original=self.host.status()['trust'];files=self.package('0.2.0')
        private=self.folder/'rotated.pem';public=self.folder/'rotated-public.pem'
        subprocess.run(['node','-e',"const c=require('crypto'),f=require('fs'),k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}));f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));",str(private),str(public)],check=True)
        files[1].unlink();subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(files[0]),str(private),str(files[1])],check=True,capture_output=True)
        self.install((files[0],files[1],public));self.assertEqual(len(self.host.status()['trust']),2)
        self.host.change('rollback','sdk-example-geometry');self.assertEqual(self.host.status()['trust'],original)
        self.host.change('rollback','sdk-example-geometry');self.assertEqual(len(self.host.status()['trust']),2);self.preserved()

    def test_quiesce_failure_cancels_prepared_journals_without_writes(self):
        from unittest.mock import patch
        import lifecycle
        self.install();files=self.package('0.2.0');prior=(self.root/REGISTRY).read_bytes()
        with patch.object(self.host.controller,'pause',side_effect=RuntimeError('injected stop refusal')):
            with self.assertRaisesRegex(RuntimeError,'stop refusal'):self.install(files)
        self.assertFalse(self.host.pending.exists());self.assertEqual((self.root/REGISTRY).read_bytes(),prior)
        archive=self.folder/'cli-update.tar.gz';_,payload=load_archive(next(p for p in self.archives if p.name.startswith('a5CLI-')));build_archive(archive,'a5CLI','0.5.3',payload)
        with patch.object(lifecycle,'pause_native',side_effect=RuntimeError('injected stop refusal')):
            with self.assertRaisesRegex(RuntimeError,'stop refusal'):self.four.change(install=[archive])
        self.assertFalse(self.four.pending.exists());self.preserved()
        self.host.change('uninstall','sdk-example-geometry');key=self.host.status()['trust'][0]['sha256']
        with patch.object(self.host.controller,'pause',side_effect=RuntimeError('injected stop refusal')):
            with self.assertRaisesRegex(RuntimeError,'stop refusal'):self.host.remove_trust(key)
        self.assertFalse(self.host.pending.exists());self.assertTrue((self.root/TRUST/(key+'.pem')).exists())

    def test_four_package_crash_recovers_native_after_stop_and_after_resume(self):
        self.install();archive=self.folder/'cli-update.tar.gz';_,payload=load_archive(next(p for p in self.archives if p.name.startswith('a5CLI-')));build_archive(archive,'a5CLI','0.5.3',payload)
        code="""import os,sys
sys.path.insert(0,sys.argv[1]);from lifecycle import FixtureDevice
h=FixtureDevice(sys.argv[2])
def fail(i):
 if i==2:os._exit(79)
def checked(boot):os._exit(80)
h.change(install=[sys.argv[3]],**({'after_write':fail} if sys.argv[4]=='apply' else {'check':checked}))
"""
        for phase,expected in [('apply',79),('resume',80)]:
            run=subprocess.run([sys.executable,'-B','-c',code,str(ROOT/'foundation/host'),str(self.root),str(archive),phase],capture_output=True)
            self.assertEqual(run.returncode,expected,run.stderr.decode())
            self.assertEqual(self.four.recover()['phase'],'rolled-back')
            self.assertTrue(self.host.status()['runtime']['packages']['sdk-example-geometry']['loaded']);self.preserved()

    def test_newly_failed_survivor_rejects_commit_and_can_be_removed(self):
        self.install();trigger=self.root/'reject-other';project=self.folder/'other';(project/'build').mkdir(parents=True)
        source=(ROOT/'foundation/sdk/templates/native-capability/src/example_slot.c').read_text().replace('sdk-example-geometry','other')
        source='#include <unistd.h>\n__attribute__((constructor)) static void gate(void){if(access('+json.dumps(str(trigger))+',F_OK)==0)_exit(23); }\n'+source
        file=project/'other.c';file.write_text(source)
        library=project/'build/liba5_cap_example.so'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(file),'-o',str(library)],check=True,capture_output=True)
        put(project/'capability.json',canonical({'id':'other','version':'0.1.0','kind':'native-capability','api':'a5-capability-sdk/v1','abi':1,'slots':['photo-geometry'],'library':'liba5_cap_example.so','entry':'other.c'}))
        archive=project/'other.tar.gz';pack(project,archive,fixture=True);signature=project/'other.sig'
        subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(archive),str(self.private),str(signature)],check=True,capture_output=True)
        self.host.change('install','other',archive,signature,self.public)
        self.assertTrue(self.host.status()['runtime']['packages']['other']['loaded'])
        def fail_survivor(index):
            if index==0:trigger.write_bytes(b'constructor now rejects reload')
        with self.assertRaisesRegex(RuntimeError,'unhealthy packages: other'):
            self.host.change('uninstall','sdk-example-geometry',after_write=fail_survivor)
        self.assertEqual(self.host.status()['installed'],{'other':'0.1.0','sdk-example-geometry':'0.1.0'})
        self.assertFalse(self.host.pending.exists())
        self.host.change('uninstall','other')  # No trapped journal or fake healthy survivor.
        self.assertTrue(self.host.status()['runtime']['packages']['sdk-example-geometry']['loaded']);self.preserved()

    def test_native_cli_signed_import_test_runs_real_workers(self):
        files=self.package();env={**os.environ,'A5_CRYPTO_LIBRARY':CRYPTO or ''}
        run=subprocess.run([sys.executable,'-B',str(ROOT/'tools/a5ext'),'import-test',str(files[0]),'--public-key',str(files[2]),'--signature',str(files[1]),'--fixture',str(self.root),'--host-fixture','--host-policy',str(self.policy)],capture_output=True,text=True,env=env)
        self.assertEqual(run.returncode,0,run.stderr);result=json.loads(run.stdout)
        self.assertTrue(result['baseline_unchanged']);self.assertTrue(result['runtime']['runtime']['packages']['sdk-example-geometry']['loaded'])
        self.assertEqual(self.host.status()['installed'],{});self.preserved()

    def test_tool_dependencies_are_explicit_on_both_generations(self):
        import io,tarfile
        from manifest import pack as pack_tool,load as load_tool,describe as describe_tool
        from packages import json_bytes
        from file_transaction import File
        from sdk_device import SDKDevice
        modern=self.folder/'tool.tar.gz';pack_tool(ROOT/'examples/example-health',modern)
        sdk=SDKDevice(self.root,self.root/'.sdk-journal');sdk.change('example-health',modern)
        self.assertEqual(sdk.run('example-health')['packages']['foundation'],'0.5.2')
        sdk.change('example-health')
        doc,payload=load_tool(modern);legacy=describe_tool('example-health','0.1.0',payload,'>=0.4.2,<0.5.0')
        archive=self.folder/'legacy-tool.tar.gz'
        with tarfile.open(archive,'w:gz') as tar:
            for name,value in {'manifest.json':File(json_bytes(legacy)),**payload}.items():
                row=tarfile.TarInfo(name);row.mode=value.mode;row.size=len(value.data);tar.addfile(row,io.BytesIO(value.data))
        with self.assertRaisesRegex(RuntimeError,'dependency'):sdk.change('example-health',archive)
        self.four.change(remove=['foundation','a5CLI','photo-enhance','devtools-ui']);self.four.change(install=common.PACKAGES)
        sdk.change('example-health',archive)
        with self.assertRaisesRegex(ValueError,'SDK tool'):self.four.change(install=self.archives)
        sdk.change('example-health');self.four.change(install=self.archives)
        self.preserved()

    def test_signed_invalid_contracts_are_rejected_by_workbench(self):
        import copy,io,tarfile
        from capability_manifest import archive_bytes
        files=self.package();doc,payload=archive_bytes(files[0].read_bytes(),True)
        app=Workbench(self.bundles,self.folder/'negative-imports',self.four,trusted_keys=[self.public],host_fixture=True)
        variants=[]
        for change in ('abi','slot','profile','dependency','path','mode'):
            bad=copy.deepcopy(doc)
            if change=='abi':bad['sdk']['abi']=2
            elif change=='slot':bad['sdk']['slots']=['arbitrary-hook']
            elif change=='profile':bad['sdk']['profile']='other'
            elif change=='dependency':bad['requires']['foundation']='>=0.4.2'
            elif change=='path':bad['files'][0]['path']='../user-media'
            else:bad['files'][0]['mode']=0o666
            archive=self.folder/(change+'.tar.gz')
            with tarfile.open(archive,'w:gz') as tar:
                for name,body in {'manifest.json':canonical(bad),**payload}.items():
                    row=tarfile.TarInfo(name);row.mode=0o644;row.size=len(body);tar.addfile(row,io.BytesIO(body))
            signature=archive.with_suffix('.sig');subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(archive),str(self.private),str(signature)],check=True,capture_output=True)
            with self.subTest(change=change),self.assertRaises(ValueError):
                app.import_archive(archive,hashlib.sha256(archive.read_bytes()).hexdigest(),base64.b64encode(signature.read_bytes()).decode())
        self.assertFalse((self.root/REGISTRY).exists());self.assertEqual(app.native_available(),{});self.preserved()

    def test_service_restart_loads_same_signed_ledger_once(self):
        self.install();before=self.host.status()['runtime'];self.host.controller.shutdown()
        self.host.controller.activate();after=self.host.status()['runtime']
        self.assertNotEqual(before['pid'],after['pid']);self.assertEqual(before['ledger_sha256'],after['ledger_sha256'])
        self.assertTrue(after['packages']['sdk-example-geometry']['loaded']);self.preserved()

    def test_idle_worker_death_never_keeps_a_loaded_status(self):
        import signal,time
        self.install();service=self.host.status()['runtime']['pid']
        table=subprocess.check_output(['ps','-axo','pid=,ppid=,command='],text=True)
        exact=str(self.root/'data/local/a5-2x/foundation/capability_worker.py')
        children=[int(fields[0]) for line in table.splitlines() if len(fields:=line.strip().split(None,2))==3 and int(fields[1])==service and exact in fields[2]]
        self.assertEqual(len(children),1);os.kill(children[0],signal.SIGKILL)
        for _ in range(20):
            record=self.host.status()['runtime']['packages']['sdk-example-geometry']
            if record['fused']:break
            time.sleep(.01)
        self.assertTrue(record['fused']);self.assertFalse(record['loaded']);self.assertIn('outside a callback',record['last_error'])
        self.host.change('uninstall','sdk-example-geometry');self.preserved()

    def test_old_foundation_refuses_import_and_install(self):
        self.four.change(remove=['foundation','a5CLI','photo-enhance','devtools-ui']);self.four.change(install=common.PACKAGES)
        files=self.package()
        with self.assertRaisesRegex(RuntimeError,'Foundation >=0.5'):self.install(files)
        app=Workbench(common.DIST,self.folder/'old-imports',self.four,trusted_keys=[self.public],host_fixture=True)
        with self.assertRaisesRegex(RuntimeError,'Foundation >=0.5'):app.import_archive(files[0],hashlib.sha256(files[0].read_bytes()).hexdigest(),base64.b64encode(files[1].read_bytes()).decode())
        self.assertFalse((self.root/REGISTRY).exists())

if __name__=='__main__':unittest.main()
