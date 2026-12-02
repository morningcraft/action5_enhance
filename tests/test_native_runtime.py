"""SD2 executable-library tests. All roots and signatures are private fixtures."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'foundation/runtime'))
from capability_slots import SlotManager, POLICY, STATE
from capability_manifest import PROFILE, BASE, canonical, pack, decode, validate, archive_bytes, REGISTRY
from capability_crypto import verify
from test_capability_sdk import host_compiler

CRYPTO=os.environ.get('A5_CRYPTO_LIBRARY')
if not CRYPTO and Path('/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib').is_file():
    CRYPTO='/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib'


def put(path,data,mode=0o600):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data);path.chmod(mode)


class NativeRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='a5-native-tests-');cls.base=Path(cls.temp.name).resolve()
        cls.private=cls.base/'private.pem';cls.public=cls.base/'public.pem'
        subprocess.run(['node','-e',"const c=require('crypto'),f=require('fs');const k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}));f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));",str(cls.private),str(cls.public)],check=True)
        cls.policy=cls.base/'policy.dylib'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',
            str(ROOT/'foundation/runtime/capability_policy.c'),'-ldl','-o',str(cls.policy)],check=True,capture_output=True)
        cls.example=cls.base/'example.so'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),
            str(ROOT/'foundation/sdk/templates/native-capability/src/example_slot.c'),'-o',str(cls.example)],check=True,capture_output=True)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def setUp(self):
        self.tempdir=tempfile.TemporaryDirectory(prefix='a5-native-root-',dir='/tmp');self.root=Path(self.tempdir.name).resolve()
        put(self.root/'.a5-native-fixture.json',canonical({'schema':1,'profile':PROFILE,'boot':'fixture-boot'}))
        put(self.root/POLICY,self.policy.read_bytes(),0o644)
        self.state={'protocol':2,'profile':PROFILE,'packages':{'foundation':{'id':'foundation','version':'0.5.0','files':[{'path':POLICY,'mode':0o644,'sha256':hashlib.sha256(self.policy.read_bytes()).hexdigest()}]}}}
        put(self.root/'trust/public.pem',self.public.read_bytes(),0o644)
        self.managers=[];self.publish()

    def tearDown(self):
        for manager in self.managers:manager.close()
        self.tempdir.cleanup()

    def publish(self):
        four={k:v for k,v in self.state['packages'].items() if 'sdk' not in v}
        native={k:{'manifest':v,'archive_sha256':hashlib.sha256((self.root/BASE/k/'package.tar.gz').read_bytes()).hexdigest(),
                   'key_sha256':hashlib.sha256(self.public.read_bytes()).hexdigest()}
                for k,v in self.state['packages'].items() if 'sdk' in v}
        put(self.root/STATE,canonical({**self.state,'packages':four}))
        put(self.root/REGISTRY,canonical({'schema':1,'protocol':2,'profile':PROFILE,'packages':native}))
        put(self.root/'run/a5-2x/foundation-status.json',canonical({'protocol':2,'ready':True,'packages':{k:v['version'] for k,v in four.items()}}))

    def install(self,lib=None,slots=None,package='sdk-example-geometry',signature=True):
        project=self.root/('project-'+package);(project/'build').mkdir(parents=True,exist_ok=True)
        name='liba5_cap_example.so'
        put(project/'build'/name,(lib or self.example).read_bytes(),0o644)
        spec={'id':package,'version':'0.1.0','kind':'native-capability','api':'a5-capability-sdk/v1','abi':1,
              'slots':slots or ['photo-geometry'],'library':name,'entry':'src/example_slot.c'}
        put(project/'capability.json',canonical(spec));archive=project/'package.tar.gz'
        doc=pack(project,archive,fixture=True);folder=self.root/BASE/package
        put(folder/'package.tar.gz',archive.read_bytes())
        sig=folder/'package.sig'
        if signature:
            subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(archive),str(self.private),str(sig)],check=True,capture_output=True)
            sig.chmod(0o600)
        for row in doc['files']:put(self.root/row['path'],(project/'build'/name).read_bytes(),0o644)
        self.state['packages'][package]=doc;self.publish();return doc

    def manager(self,**kwargs):
        manager=SlotManager(self.root,trusted_keys=[self.root/'trust/public.pem'],crypto_library=CRYPTO,**kwargs)
        self.managers.append(manager);manager.start(background=False);return manager

    def compile(self,body,*,slot='photo-geometry',extra='',info_abi=1,bitmap=None,constructor=''):
        bit={'photo-geometry':16,'preview-frame':2,'jpeg-return':1,'device-command':8,'gui-page':4}[slot] if bitmap is None else bitmap
        signatures={'photo-geometry':'int a5_slot_photo_geometry(const A5GeometryRequest *r,A5GeometryResult *out,char *error,size_t error_size)',
                    'preview-frame':'int a5_slot_preview_frame(A5PreviewRequest *r,char *error,size_t error_size)',
                    'jpeg-return':'int a5_slot_jpeg_return(A5JpegRequest *r,char *error,size_t error_size)',
                    'device-command':'int a5_slot_device_command(const char *name,const char *input,char *out,size_t output_size,char *error,size_t error_size)',
                    'gui-page':'int a5_slot_gui_register(const A5GuiContext *r,char *error,size_t error_size)'}
        code='#include "a5_capability.h"\n#include <unistd.h>\n#include <fcntl.h>\n#include <string.h>\n#include <sys/socket.h>\n#include <netinet/in.h>\n#include <errno.h>\n'+constructor+'\n'
        code+=f'static const A5CapabilityInfo info={{{info_abi},{bit},"sdk-example-geometry","0.1.0"}};\nconst A5CapabilityInfo *a5_capability_info(void){{return &info;}}\n'
        code+=signatures[slot]+'{'+body+'}\n'+extra
        source=self.root/'variant.c';source.write_text(code);lib=self.root/'variant.so'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(source),'-o',str(lib)],check=True,capture_output=True)
        return lib

    def test_signed_geometry_load_and_dispatch(self):
        self.install();m=self.manager();self.assertTrue(m.status()['packages']['sdk-example-geometry']['loaded'],m.status())
        answer=m.dispatch('photo-geometry',{'mode':1,'width':7296,'height':5472})
        self.assertTrue(answer['applied'],(answer,m.status()))
        self.assertEqual(answer['value'],{'abi':1,'x':1824,'y':1368,'width':3648,'height':2736})
        self.assertTrue(m.flush());status=decode((self.root/'run/a5-2x/sdk/status.json').read_bytes())
        self.assertEqual(status['packages']['sdk-example-geometry']['successes'],1)

    def test_unsigned_rejected(self):
        self.install(signature=False);m=self.manager();self.assertFalse(m.status()['packages']['sdk-example-geometry']['loaded'])

    def test_error_fuses_after_three_and_persists_same_boot(self):
        self.install(self.compile('return A5_EINVAL;'));m=self.manager()
        for _ in range(3):
            result=m.dispatch('photo-geometry',{'mode':0,'width':100,'height':100});self.assertTrue(result['fallback'])
        record=m.status()['packages']['sdk-example-geometry'];self.assertTrue(record['fused']);self.assertEqual(record['failures'],3)
        m.flush();m.close();self.managers.remove(m)
        again=self.manager();self.assertTrue(again.status()['packages']['sdk-example-geometry']['fused']);self.assertFalse(again.executors)

    def test_hanging_slot_is_killed_and_stock_is_preserved(self):
        self.install(self.compile('for(;;){}'));m=self.manager();start=time.monotonic()
        result=m.dispatch('photo-geometry',{'mode':0,'width':100,'height':100})
        self.assertTrue(result['fallback']);self.assertEqual(result['value']['width'],100)
        self.assertLess(time.monotonic()-start,.2);self.assertTrue(m.status()['packages']['sdk-example-geometry']['fused'])

    def test_worker_crash_does_not_crash_caller(self):
        self.install(self.compile('*(volatile int*)0=1; return 0;'));m=self.manager()
        result=m.dispatch('photo-geometry',{'mode':0,'width':100,'height':100});self.assertTrue(result['fallback']);self.assertTrue(m.status()['packages']['sdk-example-geometry']['fused'])

    def test_source_buffer_is_read_only_and_original_is_unchanged(self):
        self.install(self.compile('((unsigned char*)r->data)[0]=99; r->out_size=0; return 0;',slot='preview-frame'),['preview-frame'])
        m=self.manager();source=bytes(range(16));result=m.dispatch('preview-frame',{'width':2,'height':2,'pixel_format':2,'data':source})
        self.assertTrue(result['fallback']);self.assertIs(result['value'],source);self.assertEqual(source,bytes(range(16)))
        self.assertTrue(m.status()['packages']['sdk-example-geometry']['fused'])

    def test_preview_success_uses_bounded_owned_copy(self):
        self.install(self.compile('memcpy(r->out,r->data,r->size); r->out[0]=99; r->out_size=r->size; return 0;',slot='preview-frame'),['preview-frame'])
        m=self.manager();data=bytes(range(16));result=m.dispatch('preview-frame',{'width':2,'height':2,'pixel_format':2,'data':data})
        self.assertTrue(result['applied'],(result,m.status()));self.assertEqual(result['value'][0],99);self.assertEqual(data[0],0)

    def test_wrong_native_abi_rejected_before_slot(self):
        self.install(self.compile('for(;;){}',info_abi=2));m=self.manager();self.assertFalse(m.status()['packages']['sdk-example-geometry']['loaded'])

    def test_policy_blocks_constructor_filesystem_write(self):
        sentinel=self.root/'must-not-exist';literal=json.dumps(str(sentinel))
        ctor='__attribute__((constructor)) static void probe(void){int fd=open('+literal+',O_WRONLY|O_CREAT,0600);if(fd>=0){write(fd,"x",1);close(fd);}}'
        self.install(self.compile('out->abi=1;out->width=r->width;out->height=r->height;return 0;',constructor=ctor))
        m=self.manager();self.assertTrue(m.status()['packages']['sdk-example-geometry']['loaded'],m.status());self.assertFalse(sentinel.exists())

    def test_old_foundation_has_no_runtime_writes(self):
        self.state['packages']['foundation']['version']='0.4.2';self.publish()
        before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        m=self.manager();self.assertFalse(m.status()['enabled'])
        after={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()};self.assertEqual(before,after)

    def test_wrong_key_and_tampered_installed_library_are_rejected(self):
        doc=self.install()
        put(self.root/'trust/public.pem',b'not a public key',0o644)
        m=self.manager();self.assertFalse(m.status()['packages'][doc['id']]['loaded'])
        m.close();self.managers.remove(m)
        put(self.root/'trust/public.pem',self.public.read_bytes(),0o644)
        put(self.root/doc['files'][0]['path'],b'tampered signed file',0o644)
        m=self.manager();self.assertFalse(m.status()['packages'][doc['id']]['loaded'])

    def test_valid_public_key_rejects_corrupted_signature(self):
        doc=self.install();sig=self.root/BASE/doc['id']/'package.sig'
        damaged=bytearray(sig.read_bytes());damaged[0]^=1;put(sig,bytes(damaged))
        m=self.manager();self.assertFalse(m.status()['packages'][doc['id']]['loaded'])

    def test_host_fixture_archive_is_never_production_payload(self):
        doc=self.install();raw=(self.root/BASE/doc['id']/'package.tar.gz').read_bytes()
        with self.assertRaises(ValueError):archive_bytes(raw,fixture=False)

    def test_writable_or_symlink_library_is_rejected(self):
        doc=self.install();library=self.root/doc['files'][0]['path'];library.chmod(0o666)
        m=self.manager();self.assertFalse(m.status()['packages'][doc['id']]['loaded'])
        m.close();self.managers.remove(m)
        target=self.root/'outside.so';library.rename(target);library.symlink_to(target)
        m=self.manager();self.assertFalse(m.status()['packages'][doc['id']]['loaded'])

    def test_unsigned_constructor_is_not_executed(self):
        sentinel=self.root/'unsigned-must-not-exist'
        ctor='__attribute__((constructor)) static void probe(void){int fd=open('+json.dumps(str(sentinel))+',O_WRONLY|O_CREAT,0600);if(fd>=0)close(fd);}'
        self.install(self.compile('return 0;',constructor=ctor),signature=False)
        self.manager();self.assertFalse(sentinel.exists())

    def test_manifest_unknown_abi_slot_profile_and_traversal_reject(self):
        original=self.install()
        mutations=[('sdk',{'api':'a5-capability-sdk/v1','abi':2,'profile':PROFILE,'slots':['photo-geometry'],'libraries':['liba5_cap_example.so']}),
                   ('sdk',{'api':'a5-capability-sdk/v1','abi':1,'profile':PROFILE,'slots':['unknown'],'libraries':['liba5_cap_example.so']}),
                   ('profile','unknown'),('id','../other'),('requires',{'foundation':'>=0.4.2'})]
        for field,value in mutations:
            doc=copy.deepcopy(original);doc[field]=value
            with self.assertRaises(ValueError):validate(doc,fixture=True)

    def test_native_exports_and_info_bitmap_must_match(self):
        extra='int a5_slot_gui_register(const A5GuiContext *r,char *e,size_t n){return 0;}'
        self.install(self.compile('return 0;',extra=extra));m=self.manager()
        self.assertFalse(m.status()['packages']['sdk-example-geometry']['loaded'])

    def test_library_identity_must_match_manifest(self):
        self.install(package='different-package');m=self.manager()
        self.assertFalse(m.status()['packages']['different-package']['loaded'])

    def test_output_capacity_and_geometry_bounds_fuse_without_applying(self):
        self.install(self.compile('out->width=r->width+1;out->height=1;return 0;'))
        m=self.manager();r=m.dispatch('photo-geometry',{'width':100,'height':100,'mode':0})
        self.assertTrue(r['fallback']);self.assertEqual(r['value']['width'],100)
        self.assertTrue(m.status()['packages']['sdk-example-geometry']['fused'])

    def test_preview_invalid_size_is_never_copied(self):
        self.install(self.compile('r->out_size=r->out_capacity+1;return 0;',slot='preview-frame'),['preview-frame'])
        m=self.manager();data=b'12345678'
        r=m.dispatch('preview-frame',{'data':data,'width':2,'height':1,'pixel_format':2,'capacity':8})
        self.assertTrue(r['fallback']);self.assertIs(r['value'],data)
        self.assertTrue(m.status()['packages']['sdk-example-geometry']['fused'])

    def test_invalid_host_request_does_not_fuse_library(self):
        self.install();m=self.manager()
        for _ in range(4):m.dispatch('photo-geometry',{'width':0,'height':100,'mode':0})
        r=m.status()['packages']['sdk-example-geometry'];self.assertEqual(r['calls'],0);self.assertFalse(r['fused'])

    def test_no_registered_slot_is_passthrough(self):
        self.install();m=self.manager();source=b'12345678'
        r=m.dispatch('preview-frame',{'data':source,'width':2,'height':1,'pixel_format':2})
        self.assertFalse(r['applied']);self.assertEqual(r['value'],source)

    def test_async_start_and_dispatch_do_not_wait_for_loading(self):
        self.install(self.compile('return 0;',constructor='__attribute__((constructor)) static void wait_forever(void){for(;;){}}'))
        m=SlotManager(self.root,trusted_keys=[self.root/'trust/public.pem'],crypto_library=CRYPTO,startup_seconds=.1);self.managers.append(m)
        start=time.monotonic();m.start()
        self.assertLess(time.monotonic()-start,.1)
        r=m.dispatch('photo-geometry',{'width':100,'height':100,'mode':0});self.assertTrue(r['fallback'])
        m.wait_ready();self.assertFalse(m.status()['packages']['sdk-example-geometry']['loaded'])

    def test_removal_and_process_restart_never_reload_removed_capability(self):
        self.install();m=self.manager();m.close();self.managers.remove(m)
        self.state['packages'].pop('sdk-example-geometry');self.publish()
        shutil.rmtree(self.root/BASE/'sdk-example-geometry')
        again=self.manager();self.assertEqual(again.status()['packages'],{});self.assertFalse(again.executors)

    def test_foreign_status_symlink_is_not_overwritten(self):
        self.install();outside=self.root/'protected';outside.write_bytes(b'untouched')
        path=self.root/'run/a5-2x/sdk/status.json';path.parent.mkdir(parents=True);path.symlink_to(outside)
        m=self.manager();self.assertFalse(m.executors);self.assertEqual(outside.read_bytes(),b'untouched')

    def test_bounded_rotating_error_logs(self):
        self.install(self.compile('return A5_EINVAL;'));m=self.manager();m.flush()
        folder=self.root/'data/local/a5-2x/logs/sdk';folder.mkdir(parents=True,exist_ok=True)
        put(folder/'sdk-example-geometry.log',b'x'*16380)
        m.dispatch('photo-geometry',{'width':100,'height':100,'mode':0});m.flush()
        self.assertLessEqual((folder/'sdk-example-geometry.log').stat().st_size,16384)
        self.assertLessEqual((folder/'sdk-example-geometry.log.1').stat().st_size,16384)

    def test_gui_callback_receives_no_foreign_gui_pointer(self):
        self.install(self.compile('return r->user?A5_EINVAL:0;',slot='gui-page'),['gui-page'])
        m=self.manager();r=m.dispatch('gui-page',{'package_id':'sdk-example-geometry'})
        self.assertTrue(r['applied']);self.assertTrue(r['value']['registration_callback'])

    def test_device_command_executes_only_declared_json_slot(self):
        self.install(self.compile('strcpy(out,"{\\"ok\\":true}");return 0;',slot='device-command'),['device-command'])
        m=self.manager();r=m.dispatch('device-command',{'name':'health','input':{'read':True}})
        self.assertTrue(r['applied'],(r,m.status()));self.assertEqual(r['value'],{'ok':True})

    def test_policy_blocks_fork_and_outbound_connect(self):
        lib=self.compile('if(fork()!=-1)return A5_EINTERNAL;int fd=socket(AF_INET,SOCK_STREAM,0);if(fd>=0){struct sockaddr_in target={0};target.sin_family=AF_INET;target.sin_port=htons(9);target.sin_addr.s_addr=htonl(0x7f000001);int rc=connect(fd,(struct sockaddr*)&target,sizeof(target));int blocked=rc==-1&&(errno==EPERM||errno==EACCES);close(fd);if(!blocked)return A5_EINTERNAL;}strcpy(out,"{}");return 0;',slot='device-command')
        self.install(lib,['device-command']);m=self.manager();r=m.dispatch('device-command',{'name':'policy-probe','input':{}})
        self.assertTrue(r['applied'],(r,m.status()))

    def test_c_forwarding_library_calls_broker_without_vendor_symbols(self):
        import ctypes as C
        from capability_broker import SlotBroker
        self.install();m=self.manager();broker=SlotBroker(m);self.assertTrue(broker.start())
        path=self.root/'client.dylib'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),
                        str(ROOT/'foundation/runtime/capability_client.c'),'-pthread','-o',str(path)],check=True,capture_output=True)
        lib=C.CDLL(str(path));lib.a5_foundation_open.argtypes=[C.c_char_p];lib.a5_foundation_open.restype=C.c_void_p
        lib.a5_foundation_close.argtypes=[C.c_void_p]
        from test_capability_sdk import GeometryRequest,GeometryResult
        lib.a5_foundation_geometry.argtypes=[C.c_void_p,C.POINTER(GeometryRequest),C.POINTER(GeometryResult)]
        session=None
        try:
            session=lib.a5_foundation_open(os.fsencode(broker.path));self.assertTrue(session)
            request=GeometryRequest(1,1,7296,5472);result=GeometryResult(1)
            rc=lib.a5_foundation_geometry(session,C.byref(request),C.byref(result))
            # A two-hop host process call may exhaust the real 1 ms budget.
            # This is functional/fallback verification, not a latency benchmark.
            self.assertIn(rc,(0,-5),m.status())
            if rc==0:self.assertEqual((result.x,result.y,result.width,result.height),(1824,1368,3648,2736))
            else:self.assertEqual((result.x,result.y,result.width,result.height),(0,0,0,0))
            broker.close()
            # An unavailable broker must not SIGPIPE/kill the caller.
            self.assertNotEqual(lib.a5_foundation_geometry(session,C.byref(request),C.byref(result)),0)
        finally:
            if session:lib.a5_foundation_close(session)
            broker.close()

    def test_c_preview_forwarding_preserves_source_and_rejects_overlap(self):
        import ctypes as C
        from capability_broker import SlotBroker
        from capability_worker import Preview
        self.install(self.compile('memcpy(r->out,r->data,r->size);r->out[0]=99;r->out_size=r->size;return 0;',slot='preview-frame'),['preview-frame'])
        m=self.manager();broker=SlotBroker(m);self.assertTrue(broker.start())
        path=self.root/'bulk-client.dylib'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),
                        str(ROOT/'foundation/runtime/capability_client.c'),'-pthread','-o',str(path)],check=True,capture_output=True)
        lib=C.CDLL(str(path));lib.a5_foundation_open.argtypes=[C.c_char_p];lib.a5_foundation_open.restype=C.c_void_p
        lib.a5_foundation_close.argtypes=[C.c_void_p];lib.a5_foundation_preview.argtypes=[C.c_void_p,C.POINTER(Preview)]
        session=None
        try:
            session=lib.a5_foundation_open(os.fsencode(broker.path));self.assertTrue(session)
            source=(C.c_ubyte*16)(*range(16));output=(C.c_ubyte*16)()
            request=Preview(1,2,2,2,C.cast(source,C.POINTER(C.c_ubyte)),16,C.cast(output,C.POINTER(C.c_ubyte)),16,0)
            rc=lib.a5_foundation_preview(session,C.byref(request))
            # Under host scheduling pressure the fixed 8ms C deadline may win;
            # that must preserve the stock copy rather than corrupt a frame.
            self.assertIn(rc,(0,-5),m.status())
            if rc==0:self.assertEqual(request.out_size,16);self.assertEqual(output[0],99)
            else:self.assertEqual(request.out_size,0);self.assertEqual(bytes(output),bytes(16))
            self.assertEqual(bytes(source),bytes(range(16)))
            request.out=C.cast(source,C.POINTER(C.c_ubyte));request.out_size=9
            self.assertNotEqual(lib.a5_foundation_preview(session,C.byref(request)),0)
            self.assertEqual(request.out_size,0);self.assertEqual(bytes(source),bytes(range(16)))
        finally:
            if session:lib.a5_foundation_close(session)
            broker.close()

    def test_jpeg_return_copies_only_complete_matching_dimensions(self):
        # Structural JPEG fixture: tests the boundary validator, not a decoder.
        source=bytes.fromhex('ffd8ffc0000b080001000101011100ffd9')
        self.install(self.compile('memcpy(r->out,r->data,r->size);r->out_size=r->size;return 0;',slot='jpeg-return'),['jpeg-return'])
        m=self.manager();r=m.dispatch('jpeg-return',{'data':source,'width':1,'height':1})
        self.assertTrue(r['applied'],(r,m.status()));self.assertEqual(r['value'],source)
        rejected=m.dispatch('jpeg-return',{'data':source,'width':2,'height':1})
        self.assertTrue(rejected['fallback']);self.assertIs(rejected['value'],source)

    def test_ed25519_rfc_vector_and_tampered_message(self):
        pem=b'-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo=\n-----END PUBLIC KEY-----\n'
        signature=bytes.fromhex('e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b')
        self.assertTrue(verify(b'',signature,pem,CRYPTO))
        with self.assertRaises(ValueError):verify(b'tampered',signature,pem,CRYPTO)

    def test_native_cli_build_pack_validate_and_block_old_installer(self):
        project=self.root/'cli-project';tool=ROOT/'tools/a5ext'
        def run(*args):return subprocess.run([sys.executable,'-B',str(tool),*map(str,args)],capture_output=True,text=True)
        self.assertEqual(run('new','demo','--slot','photo-geometry','--output',project).returncode,0)
        zig=os.environ.get('A5_ZIG') or shutil.which('zig')
        if not zig:self.skipTest('Zig target compiler is unavailable')
        built=run('build',project,'--zig',zig);self.assertEqual(built.returncode,0,built.stderr)
        archive=project/'demo.tar.gz';packed=run('pack',project,'--output',archive);self.assertEqual(packed.returncode,0,packed.stderr)
        checked=run('validate',archive);self.assertEqual(checked.returncode,0,checked.stderr)
        self.assertIn('"sdk"',checked.stdout)
        sig=project/'demo.sig';self.assertEqual(run('sign',archive,'--private-key',self.private,'--output',sig).returncode,0)
        result=run('install',archive,'--public-key',self.public,'--signature',sig,'--fixture',self.root)
        self.assertNotEqual(result.returncode,0);self.assertIn('fixture marker',result.stderr)


if __name__=='__main__':unittest.main()
