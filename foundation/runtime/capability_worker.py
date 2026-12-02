"""Private prewarmed native-slot executor. Never imported into a camera process."""
import ctypes as C
import json
import mmap
import os
import resource
import sys

ABI = 1
MAX_BYTES = 16 * 1024 * 1024
MAX_CONTROL = 32768
SLOTS = {'jpeg-return': ('a5_slot_jpeg_return', 1), 'preview-frame': ('a5_slot_preview_frame', 2),
         'gui-page': ('a5_slot_gui_register', 4), 'device-command': ('a5_slot_device_command', 8),
         'photo-geometry': ('a5_slot_photo_geometry', 16)}
U = C.c_uint32
P = C.POINTER(C.c_ubyte)

class Info(C.Structure):
    _fields_ = [('abi',U),('slots',U),('id',C.c_void_p),('version',C.c_void_p)]
class Jpeg(C.Structure):
    _fields_ = [('abi',U),('width',U),('height',U),('data',P),('size',C.c_size_t),
                ('metadata_json',C.c_char_p),('out',P),('out_capacity',C.c_size_t),('out_size',C.c_size_t)]
class Preview(C.Structure):
    _fields_ = [('abi',U),('width',U),('height',U),('pixel_format',U),('data',P),('size',C.c_size_t),
                ('out',P),('out_capacity',C.c_size_t),('out_size',C.c_size_t)]
class Gui(C.Structure):
    _fields_ = [('abi',U),('package_id',C.c_char_p),('user',C.c_void_p)]
class Geometry(C.Structure):
    _fields_ = [('abi',U),('mode',U),('width',U),('height',U)]
class Rectangle(C.Structure):
    _fields_ = [('abi',U),('x',U),('y',U),('width',U),('height',U)]


def emit(value):
    data=json.dumps(value,separators=(',',':'),ensure_ascii=False).encode()+b'\n'
    if len(data)>MAX_CONTROL:raise ValueError('worker response too large')
    sys.stdout.buffer.write(data);sys.stdout.buffer.flush()


def mapping(fd, protection):
    libc=C.CDLL(None,use_errno=True)
    libc.mmap.argtypes=[C.c_void_p,C.c_size_t,C.c_int,C.c_int,C.c_int,C.c_longlong]
    libc.mmap.restype=C.c_void_p
    address=libc.mmap(None,MAX_BYTES,protection,mmap.MAP_SHARED,fd,0)
    if address in (None,C.c_void_p(-1).value):raise OSError(C.get_errno(),'worker mmap')
    return C.cast(address,P)


def execute(fn, slot, packet, source, output):
    error=C.create_string_buffer(512)
    result={}
    if slot=='photo-geometry':
        request=Geometry(ABI,packet['mode'],packet['width'],packet['height']);rect=Rectangle(ABI)
        fn.argtypes=[C.POINTER(Geometry),C.POINTER(Rectangle),C.c_void_p,C.c_size_t]
        rc=fn(C.byref(request),C.byref(rect),error,len(error))
        result={'abi':rect.abi,'x':rect.x,'y':rect.y,'width':rect.width,'height':rect.height}
    elif slot in ('jpeg-return','preview-frame'):
        if slot=='jpeg-return':
            request=Jpeg(ABI,packet['width'],packet['height'],source,packet['size'],
                         packet['metadata'].encode() if packet.get('metadata') is not None else None,
                         output,packet['capacity'],0)
        else:
            request=Preview(ABI,packet['width'],packet['height'],packet['pixel_format'],source,
                            packet['size'],output,packet['capacity'],0)
        fn.argtypes=[C.POINTER(type(request)),C.c_void_p,C.c_size_t]
        rc=fn(C.byref(request),error,len(error));result={'size':request.out_size}
    elif slot=='device-command':
        reply=C.create_string_buffer(16384)
        fn.argtypes=[C.c_char_p,C.c_char_p,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t]
        rc=fn(packet['name'].encode(),packet['input'].encode(),reply,len(reply),error,len(error))
        result={'json':reply.raw.split(b'\0',1)[0].decode('utf-8','strict')}
    elif slot=='gui-page':
        if 'gui_model' in packet:
            reply=C.create_string_buffer(16384)
            fn.argtypes=[C.c_char_p,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t]
            request=json.dumps(packet['gui_model'],separators=(',',':')).encode()
            rc=fn(request,reply,len(reply),error,len(error))
            return {'rc':int(rc),'value':{'model':json.loads(reply.value) if rc==0 else None},'error':error.value.decode('utf-8','replace')[:256]}
        context=Gui(ABI,packet['package_id'].encode(),None)
        fn.argtypes=[C.POINTER(Gui),C.c_void_p,C.c_size_t]
        rc=fn(C.byref(context),error,len(error));result={'registration_callback':rc==0}
    else:raise ValueError('unknown worker slot')
    return {'rc':int(rc),'value':result,'error':error.raw.split(b'\0',1)[0].decode('utf-8','replace')[:256]}


def main():
    config=json.loads(sys.stdin.buffer.readline(MAX_CONTROL))
    source=mapping(int(sys.argv[1]),mmap.PROT_READ)
    output=mapping(int(sys.argv[2]),mmap.PROT_READ|mmap.PROT_WRITE)
    # The Foundation-owned policy is pinned before this executor is launched.
    policy=C.CDLL(config['policy']);policy.a5_capability_enter_policy.restype=C.c_int
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    resource.setrlimit(resource.RLIMIT_FSIZE,(0,0))
    resource.setrlimit(resource.RLIMIT_NOFILE,(64,64))
    if sys.platform.startswith('linux'):
        resource.setrlimit(resource.RLIMIT_AS,(256*1024*1024,256*1024*1024))
    if os.getppid()!=config['parent_pid']:raise RuntimeError('native worker owner ended before restriction')
    if policy.a5_capability_enter_policy()!=0:raise RuntimeError('native worker side-effect policy unavailable')
    if os.getppid()!=config['parent_pid']:raise RuntimeError('native worker owner ended during restriction')
    functions={};models={};handles=[];declared=set(config['slots'])
    for path in config['libraries']:
        lib=C.CDLL(path,mode=os.RTLD_LOCAL|os.RTLD_NOW);handles.append(lib)
        infofn=lib.a5_capability_info;infofn.restype=C.POINTER(Info)
        pointer=infofn()
        if not pointer:raise ValueError('missing native capability identity')
        info=pointer.contents
        libc=C.CDLL(None);libc.strnlen.argtypes=[C.c_void_p,C.c_size_t];libc.strnlen.restype=C.c_size_t
        def text(pointer):
            if not pointer:raise ValueError('missing capability identity text')
            length=libc.strnlen(pointer,64)
            if not 0<length<64:raise ValueError('capability identity text exceeds bound')
            return C.string_at(pointer,length)
        if (info.abi!=ABI or text(info.id)!=config['id'].encode() or text(info.version)!=config['version'].encode()
                or not info.slots or info.slots & ~31):raise ValueError('native identity/ABI mismatch')
        implemented={name for name,(_,bit) in SLOTS.items() if info.slots&bit}
        if not implemented<=declared or implemented & set(functions):raise ValueError('undeclared or duplicate slot provider')
        for name,(symbol,_) in SLOTS.items():
            fn=getattr(lib,symbol,None)
            if bool(fn)!=(name in implemented):raise ValueError('native exports differ from slot bitmap')
            if fn:fn.restype=C.c_int;functions[name]=fn
        model=getattr(lib,'a5_slot_gui_model',None)
        expected=config.get('gui_model')=='a5-gui-model/v1' and 'gui-page' in implemented
        if bool(model)!=expected:raise ValueError('GUI model export differs from negotiated extension')
        if model:models['gui-page']=model
    if set(functions)!=declared:raise ValueError('native libraries do not cover declared slots')
    emit({'ready':True,'slots':sorted(functions),'policy':'linux-seccomp' if sys.platform.startswith('linux') else 'macos-seatbelt'})
    while True:
        line=sys.stdin.buffer.readline(MAX_CONTROL+1)
        if not line:return
        if len(line)>MAX_CONTROL:raise ValueError('worker request too large')
        packet=json.loads(line);slot=packet['slot']
        if slot not in functions:raise ValueError('slot was not approved')
        fn=models.get(slot) if 'gui_model' in packet else functions[slot]
        if fn is None:raise ValueError('GUI model extension was not approved')
        emit(execute(fn,slot,packet,source,output))


if __name__=='__main__':
    try:main()
    except Exception as error:
        try:emit({'ready':False,'error':str(error)[:256]})
        finally:sys.exit(1)
