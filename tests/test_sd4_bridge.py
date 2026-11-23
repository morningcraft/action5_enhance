"""SD4 real forwarding interfaces on signed isolated fixtures, never an OEM device."""
import ctypes as C
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import test_native_install as base
from test_native_runtime import put,CRYPTO
from test_capability_sdk import host_compiler
from capability_manifest import pack,canonical

ROOT=base.ROOT

class Frame(C.Structure):
    _fields_=[(n,C.c_uint32) for n in ('abi','role','display','state','width','height','pixel_format')]+[('data',C.POINTER(C.c_ubyte)),('size',C.c_size_t),('row_stride',C.c_size_t)]
class Result(C.Structure):
    _fields_=[('abi',C.c_uint32),('applied',C.c_uint32),('data',C.POINTER(C.c_ubyte)),('size',C.c_size_t),('status',C.c_int32)]

class SD4BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.NativeInstallTests.setUpClass.__func__(cls)
        cls.client_library=cls.base/'foundation.dylib'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(ROOT/'foundation/runtime/capability_client.c'),str(ROOT/'foundation/runtime/capability_adapters.c'),'-pthread','-o',str(cls.client_library)],check=True,capture_output=True)
    @classmethod
    def tearDownClass(cls):base.NativeInstallTests.tearDownClass.__func__(cls)
    setUp=base.NativeInstallTests.setUp
    tearDown=base.NativeInstallTests.tearDown
    preserved=base.NativeInstallTests.preserved

    def signed_project(self,project):
        archive=project/'package.tar.gz';pack(project,archive,fixture=True);signature=project/'package.sig'
        subprocess.run(['node',str(ROOT/'tools/sign-capability.mjs'),str(archive),str(self.private),str(signature)],check=True,capture_output=True)
        return archive,signature,self.public

    def marker(self):
        source=ROOT/'examples/example-preview-marker';project=self.folder/'marker';(project/'build').mkdir(parents=True)
        shutil.copy(source/'capability.json',project/'capability.json')
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(source/'src/preview_marker.c'),'-o',str(project/'build/liba5_cap_preview_marker.so')],check=True,capture_output=True)
        self.host.change('install','sdk-example-preview-marker',*self.signed_project(project))

    def client(self):
        lib=C.CDLL(str(self.__class__.client_library));lib.a5_foundation_open.argtypes=[C.c_char_p];lib.a5_foundation_open.restype=C.c_void_p
        lib.a5_foundation_close.argtypes=[C.c_void_p]
        lib.a5_adapter_preview.argtypes=[C.c_void_p,C.POINTER(Frame),C.POINTER(C.c_ubyte),C.c_size_t,C.POINTER(Result)]
        lib.a5_foundation_gui_model.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_void_p,C.c_size_t,C.c_int]
        return lib

    def test_signed_marker_through_real_adapter_preserves_media(self):
        self.marker();lib=self.client();session=lib.a5_foundation_open(os.fsencode(self.root/'run/a5-2x/sdk/native.sock'));self.assertTrue(session)
        source=bytes([17,18,19,255]*16);input=(C.c_ubyte*64).from_buffer_copy(source);output=(C.c_ubyte*64)()
        try:
            for display in (0,1):
                frame=Frame(1,1,display,1,4,4,2,input,64,16);result=Result()
                self.assertEqual(lib.a5_adapter_preview(session,C.byref(frame),output,64,C.byref(result)),0,self.host.status())
                self.assertTrue(result.applied);self.assertEqual(bytes(input),source)
                pixels=[bytes(output[i:i+4]) for i in range(0,64,4)]
                for i,pixel in enumerate(pixels):self.assertEqual(pixel,b'\x00\xff\xff\xff' if i in (0,1,4,5) else source[i*4:i*4+4])
            for role,state in ((2,1),(3,1),(1,0),(1,2)):
                frame=Frame(1,role,0,state,4,4,2,input,64,16);result=Result()
                self.assertNotEqual(lib.a5_adapter_preview(session,C.byref(frame),output,64,C.byref(result)),0)
                self.assertFalse(result.applied);self.assertEqual(C.addressof(result.data.contents),C.addressof(input))
        finally:lib.a5_foundation_close(session)
        self.host.change('uninstall','sdk-example-preview-marker');self.assertEqual(self.host.status()['runtime']['packages'],{});self.preserved()

    def gui(self,package='sdk-gui-example',bad=False):
        project=self.folder/package;(project/'build').mkdir(parents=True)
        model={'schema':'a5-gui-model/v1','pages':[{'id':'root' if bad else 'settings','title':'SDK page','controls':[{'id':'enabled','kind':'toggle','label':'Enabled','value':False}]}]}
        false=json.dumps(model,separators=(',',':'));model['pages'][0]['controls'][0]['value']=True;true=json.dumps(model,separators=(',',':'))
        source='#include "a5_gui_model.h"\n#include <string.h>\n'
        source+=f'static const A5CapabilityInfo info={{1,4,{json.dumps(package)},"0.1.0"}};const A5CapabilityInfo *a5_capability_info(void){{return &info;}}\n'
        source+='int a5_slot_gui_register(const A5GuiContext *p,char *e,size_t n){return p->user?-1:0;}\n'
        source+='int a5_slot_gui_model(const char *q,char *out,size_t cap,char *e,size_t n){const char *reply=strstr(q,"\\\"value\\\":true")?'+json.dumps(true)+':'+json.dumps(false)+';if(strlen(reply)>=cap)return -3;strcpy(out,reply);return 0;}\n'
        file=project/'gui.c';file.write_text(source)
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(file),'-o',str(project/'build/liba5_cap_gui.so')],check=True,capture_output=True)
        put(project/'capability.json',canonical({'id':package,'version':'0.1.0','kind':'native-capability','api':'a5-capability-sdk/v1','abi':1,'slots':['gui-page'],'gui_model':'a5-gui-model/v1','library':'liba5_cap_gui.so','entry':'gui.c'}))
        self.host.change('install',package,*self.signed_project(project));return package

    def test_owned_gui_model_init_event_stale_and_uninstall(self):
        package=self.gui();lib=self.client();session=lib.a5_foundation_open(os.fsencode(self.root/'run/a5-2x/sdk/native.sock'));self.assertTrue(session)
        output=C.create_string_buffer(32768)
        try:
            def call(value,event):return lib.a5_foundation_gui_model(session,package.encode(),canonical(value),output,len(output),event)
            self.assertEqual(call({'schema':'a5-gui-model/v1','kind':'init'},0),0,self.host.status())
            initial=json.loads(output.value);self.assertEqual(initial['revision'],1)
            self.assertEqual(initial['pages'][0]['controls'][0]['object_id'],'sdk/'+package+'/settings/enabled')
            event={'schema':'a5-gui-model/v1','kind':'event','page_id':'settings','control_id':'enabled','event':'toggle','value':True,'revision':1,'generation':initial['generation']}
            self.assertEqual(call(event,1),0);changed=json.loads(output.value);self.assertTrue(changed['pages'][0]['controls'][0]['value']);self.assertEqual(changed['revision'],2)
            output.value=b'unchanged';self.assertNotEqual(call(event,1),0);self.assertEqual(output.value,b'unchanged')
        finally:lib.a5_foundation_close(session)
        self.host.change('uninstall',package);self.preserved()

    def test_forged_oem_gui_page_is_rejected_and_fused(self):
        package=self.gui(bad=True);lib=self.client();session=lib.a5_foundation_open(os.fsencode(self.root/'run/a5-2x/sdk/native.sock'));out=C.create_string_buffer(b'original',32768)
        try:self.assertNotEqual(lib.a5_foundation_gui_model(session,package.encode(),b'{"schema":"a5-gui-model/v1","kind":"init"}',out,len(out),0),0)
        finally:lib.a5_foundation_close(session)
        self.assertEqual(out.value,b'original');self.assertTrue(self.host.status()['runtime']['packages'][package]['fused']);self.preserved()

    def test_photo_callback_bridge_uses_owned_display_copy_and_default_off(self):
        self.marker()
        gate=self.root/'sdk-hint';put(gate,b'1\n')
        target=self.root/'photo-bridge.dylib'
        args=[*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),'-I',str(ROOT/'capabilities/photo-enhance/yuv_photo_runtime'),
              '-DA5_SDK_ALL_SLOTS_TEST_ONLY=1','-DA5_SDK_HINT='+json.dumps(str(gate)), '-DA5_SDK_LIBRARY='+json.dumps(str(self.__class__.client_library)),
              '-DA5_SDK_SOCKET='+json.dumps(str(self.root/'run/a5-2x/sdk/native.sock')),
              str(ROOT/'capabilities/photo-enhance/standalone_2x/sdk_bridge.c'),str(ROOT/'capabilities/photo-enhance/yuv_photo_runtime/jpeg_packet.c'),'-pthread','-o',str(target)]
        subprocess.run(args,check=True,capture_output=True)
        lib=C.CDLL(str(target));lib.a5_sdk_display_copy.argtypes=[C.POINTER(C.c_ubyte),C.c_size_t,C.c_uint,C.c_uint,C.c_uint]
        original=bytes([17,18,19,255]*16);display=(C.c_ubyte*64).from_buffer_copy(original)
        lib.a5_sdk_display_copy(display,64,4,4,0);self.assertEqual(bytes(display[:4]),b'\x00\xff\xff\xff')
        # Source/capture buffers are distinct from the owned display copy.
        self.assertEqual(original,bytes([17,18,19,255]*16))
        disabled=self.root/'disabled-bridge.dylib';args[args.index('-DA5_SDK_HINT='+json.dumps(str(gate)))]= '-DA5_SDK_HINT='+json.dumps(str(self.root/'never-enabled'))
        args[-1]=str(disabled);subprocess.run(args,check=True,capture_output=True)
        off=C.CDLL(str(disabled));off.a5_sdk_display_copy.argtypes=lib.a5_sdk_display_copy.argtypes
        stock=(C.c_ubyte*64).from_buffer_copy(original);off.a5_sdk_display_copy(stock,64,4,4,0);self.assertEqual(bytes(stock),original)
        off.a5_sdk_jpeg_packet.argtypes=[C.c_void_p,C.c_void_p];off.a5_sdk_jpeg_packet.restype=C.c_void_p
        self.assertEqual(off.a5_sdk_jpeg_packet(None,0x1234),0x1234);self.preserved()

    def test_arm64_exports_policy_default_off_and_legacy_050_layout(self):
        import struct
        from packages import load_archive,layout_for
        def exports(data):
            shoff=struct.unpack_from('<Q',data,40)[0];size,count=struct.unpack_from('<HH',data,58)
            rows=[struct.unpack_from('<IIQQQQIIQQ',data,shoff+i*size) for i in range(count)]
            names=set()
            for row in rows:
                if row[1]!=11:continue
                table=rows[row[6]];strings=data[table[4]:table[4]+table[5]]
                for at in range(row[4],row[4]+row[5],row[9]):
                    name,info,visibility,index,_,_=struct.unpack_from('<IBBHQQ',data,at)
                    if index and info>>4 in (1,2) and visibility&3==0:names.add(strings[name:].split(b'\0',1)[0].decode())
            return names
        foundation=next(p for p in self.archives if p.name.startswith('a5-foundation-'))
        doc,files=load_archive(foundation);prefix='data/local/a5-2x/foundation/'
        self.assertIn('a5_capability_enter_policy',exports(files[prefix+'liba5_capability_policy.so'].data))
        self.assertTrue({'a5_foundation_open','a5_foundation_gui_model','a5_adapter_preview','a5_adapter_jpeg','a5_adapter_geometry'}<=exports(files[prefix+'liba5_foundation_slots.so'].data))
        policy=json.loads(files[prefix+'native-adapters.json'].data);self.assertFalse(policy['enabled'])
        legacy=ROOT/'dist/sdk-sd3'/('a5-foundation-0.5.0-'+doc['profile']+'.tar.gz')
        old,oldfiles=load_archive(legacy);self.assertEqual(set(oldfiles),set(layout_for('foundation','0.5.0')))
        self.assertNotIn(prefix+'native-adapters.json',oldfiles);self.assertEqual(old['version'],'0.5.0')

    def test_enabled_jpeg_three_part_atomic_fallback_metadata_and_lifetime(self):
        import struct,time
        mock=self.root/'gst-mock.c'
        mock.write_text(r"""#include <stdlib.h>
#include <string.h>
#include <unistd.h>
typedef struct{size_t n;unsigned char *data;int heap;} Buf;
static unsigned meta,weak,freed,flags,delay,failmeta;static void(*cleanup)(void*,void*);static void*held;
size_t gst_buffer_get_size(Buf*b){return b->n;}
size_t gst_buffer_extract(Buf*b,size_t at,void*out,size_t n){if(delay)usleep(delay*1000);if(at+n>b->n)return 0;memcpy(out,b->data+at,n);return n;}
void*gst_buffer_new_allocate(void*a,size_t n,void*z){(void)a;(void)z;Buf*b=calloc(1,sizeof(*b));b->data=malloc(n);b->n=n;b->heap=1;return b;}
size_t gst_buffer_fill(Buf*b,size_t at,const void*in,size_t n){if(at+n>b->n)return 0;memcpy(b->data+at,in,n);return n;}
int gst_buffer_copy_into(Buf*b,Buf*old,int f,size_t at,size_t n){(void)b;(void)old;(void)at;(void)n;meta++;flags=f;return !failmeta;}
void gst_buffer_unref(Buf*b){if(b&&b->heap){freed++;free(b->data);free(b);}}
void gst_mini_object_weak_ref(void*sample,void*fn,void*data){(void)sample;weak++;cleanup=fn;held=data;}
void mock_reset(unsigned d,unsigned f){meta=weak=freed=flags=0;delay=d;failmeta=f;}
void mock_release(void){if(cleanup){cleanup(held,0);cleanup=0;held=0;}}
unsigned mock_metadata(void){return meta;}unsigned mock_flags(void){return flags;}unsigned mock_weak(void){return weak;}unsigned mock_freed(void){return freed;}
""")
        mocklib=self.root/'gst-mock.dylib'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2',str(mock),'-o',str(mocklib)],check=True,capture_output=True)
        gst=C.CDLL(str(mocklib),mode=os.RTLD_GLOBAL);gst.mock_reset.argtypes=[C.c_uint,C.c_uint]
        for fn in ('mock_metadata','mock_flags','mock_weak','mock_freed'):getattr(gst,fn).restype=C.c_uint
        class Buf(C.Structure):_fields_=[('n',C.c_size_t),('data',C.POINTER(C.c_ubyte)),('heap',C.c_int)]
        def jpeg(w,h):return bytes.fromhex('ffd8ffc0000b08')+struct.pack('>HH',h,w)+bytes.fromhex('01011100ffd9')
        images=[jpeg(8,4),jpeg(160,120),jpeg(960,720)]
        def packet(gap=b'',tail=b''):
            at=24;rows=[];pieces=[]
            for i,data in enumerate(images):
                if i==1:pieces.append(gap);at+=len(gap)
                rows.extend((at,at+len(data)-1));pieces.append(data);at+=len(data)
            return struct.pack('>6I',*rows)+b''.join(pieces)+tail
        def plugin(version,badpart=None):
            project=self.folder/('packet-'+version);(project/'build').mkdir(parents=True)
            code='#include "a5_capability.h"\n#include <string.h>\nstatic const A5CapabilityInfo info={1,1,"sdk-packet-copy","'+version+'"};const A5CapabilityInfo *a5_capability_info(void){return &info;}\nint a5_slot_jpeg_return(A5JpegRequest*r,char*e,size_t n){'
            if badpart:code+='if(strstr(r->metadata_json,"'+badpart+'"))return A5_EINTERNAL;'
            code+='if(r->size>r->out_capacity)return -3;memcpy(r->out,r->data,r->size);r->out_size=r->size;return 0;}'
            file=project/'copy.c';file.write_text(code)
            subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(file),'-o',str(project/'build/liba5_cap_copy.so')],check=True,capture_output=True)
            put(project/'capability.json',canonical({'id':'sdk-packet-copy','version':version,'kind':'native-capability','api':'a5-capability-sdk/v1','abi':1,'slots':['jpeg-return'],'library':'liba5_cap_copy.so','entry':'copy.c'}))
            self.host.change('install','sdk-packet-copy',*self.signed_project(project))
        plugin('0.1.0');gate=self.root/'packet-hint';put(gate,b'1\n');target=self.root/'packet-bridge.dylib'
        subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),'-I',str(ROOT/'capabilities/photo-enhance/yuv_photo_runtime'),'-DA5_SDK_ALL_SLOTS_TEST_ONLY=1','-DA5_SDK_HINT='+json.dumps(str(gate)),'-DA5_SDK_LIBRARY='+json.dumps(str(self.__class__.client_library)),'-DA5_SDK_SOCKET='+json.dumps(str(self.root/'run/a5-2x/sdk/native.sock')),str(ROOT/'capabilities/photo-enhance/standalone_2x/sdk_bridge.c'),str(ROOT/'capabilities/photo-enhance/yuv_photo_runtime/jpeg_packet.c'),'-pthread','-o',str(target)],check=True,capture_output=True)
        bridge=C.CDLL(str(target));bridge.a5_sdk_jpeg_packet.argtypes=[C.c_void_p,C.c_void_p];bridge.a5_sdk_jpeg_packet.restype=C.c_void_p
        def call(raw):
            data=(C.c_ubyte*len(raw)).from_buffer_copy(raw);original=Buf(len(raw),data,0)
            pointer=bridge.a5_sdk_jpeg_packet(0x777,C.byref(original))
            self.assertEqual(bytes(data),raw)
            if pointer==C.addressof(original):return False,raw
            result=C.cast(pointer,C.POINTER(Buf)).contents;output=C.string_at(result.data,result.n);return True,output
        gst.mock_reset(0,0);changed,data=call(packet());self.assertTrue(changed);self.assertEqual(data,packet())
        self.assertEqual(gst.mock_metadata(),1);self.assertEqual(gst.mock_flags(),7);self.assertEqual(gst.mock_weak(),1);self.assertEqual(gst.mock_freed(),0)
        gst.mock_release();self.assertEqual(gst.mock_freed(),1)
        for raw in (packet(gap=b'SIDE'),packet(tail=b'TRAILER')):
            gst.mock_reset(0,0);self.assertFalse(call(raw)[0]);self.assertEqual(gst.mock_weak(),0)
        gst.mock_reset(0,1);self.assertFalse(call(packet())[0]);self.assertEqual(gst.mock_freed(),1);self.assertEqual(gst.mock_weak(),0)
        gst.mock_reset(90,0);self.assertFalse(call(packet())[0]);self.assertEqual(gst.mock_metadata(),0)
        for version,part in (('0.2.0','thumbnail'),('0.3.0','screen')):
            plugin(version,part);self.assertEqual(bridge.a5_sdk_control_rebind(),0)
            gst.mock_reset(0,0);self.assertFalse(call(packet())[0]);self.assertEqual(gst.mock_weak(),0);self.assertEqual(gst.mock_metadata(),0)
        bridge.a5_sdk_control_detach();self.preserved()

    def test_command_adapter_targets_one_approved_package(self):
        from capability_command import execute
        for package,value in (('sdk-command-one',1),('sdk-command-two',2)):
            project=self.folder/package;(project/'build').mkdir(parents=True)
            file=project/'cmd.c';file.write_text('#include "a5_capability.h"\n#include <string.h>\nstatic const A5CapabilityInfo info={1,8,"'+package+'","0.1.0"};const A5CapabilityInfo *a5_capability_info(void){return &info;}\nint a5_slot_device_command(const char *name,const char *input,char *out,size_t cap,char *err,size_t n){strcpy(out,"{\\"owner\\":'+str(value)+'}");return 0;}')
            subprocess.run([*host_compiler(),'-shared','-fPIC','-O2','-I',str(ROOT/'foundation/sdk/include'),str(file),'-o',str(project/'build/liba5_cap_cmd.so')],check=True,capture_output=True)
            put(project/'capability.json',canonical({'id':package,'version':'0.1.0','kind':'native-capability','api':'a5-capability-sdk/v1','abi':1,'slots':['device-command'],'library':'liba5_cap_cmd.so','entry':'cmd.c'}))
            self.host.change('install',package,*self.signed_project(project))
        self.assertEqual(execute(self.root,'sdk-command-one','health',{}),{'owner':1})
        self.assertEqual(execute(self.root,'sdk-command-two','health',{}),{'owner':2})
        env={**os.environ,'A5_SDK_FIXTURE_ROOT':str(self.root),'A5_SDK_FIXTURE_PYTHON':sys.executable}
        cli=subprocess.run([str(self.root/'data/local/a5-2x/a5CLI/a5CLI'),'sdk','sdk-command-one','health'],input='{}',capture_output=True,text=True,env=env)
        self.assertEqual(cli.returncode,0,cli.stderr);self.assertEqual(json.loads(cli.stdout)['result'],{'owner':1})
        with self.assertRaises(ValueError):execute(self.root,'../system','health',{})
        with self.assertRaises(RuntimeError):execute(self.root,'sdk-command-absent','health',{})
        self.preserved()

if __name__=='__main__':unittest.main()
