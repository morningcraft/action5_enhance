"""Synchronous, read-only pinned OEM GUI power state for recovery admission.

Only reads a live exact-class object already captured by our preload. Does not
create an object, call an SDK, inject an event, or authorize from old trace data.
"""
from pathlib import Path
import hashlib,json,os,struct,subprocess,time
B=Path('/data/local/a5-2x')
GUI={'dji_gui_on_disp0':'e4b00fbbb5fb9d71e1b5bfb1dc887647','dji_gui_on_disp1':'0cbdb94f9e22b57a959181a0d9bd4050'}
_cache={}
def _hash(p):
 s=p.stat();k=(str(p),s.st_ino,s.st_size,s.st_mtime_ns)
 if k not in _cache:_cache[k]=hashlib.md5(p.read_bytes()).hexdigest()
 return _cache[k]
def _symbol(p,name):
 s=p.stat();key=('symbol',s.st_ino,s.st_size,s.st_mtime_ns,name)
 if key in _cache:return _cache[key]
 b=p.read_bytes();assert b[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',b,18)[0]==183
 off=struct.unpack_from('<Q',b,40)[0];stride,num=struct.unpack_from('<HH',b,58);assert stride==64 and num<4096
 secs=[struct.unpack_from('<IIQQQQIIQQ',b,off+i*stride) for i in range(num)]
 for sec in secs:
  if sec[1] not in(2,11):continue
  st=secs[sec[6]];strings=b[st[4]:st[4]+st[5]];assert sec[9]==24
  for q in range(sec[4],sec[4]+sec[5],24):
   n,info,other,idx,val,size=struct.unpack_from('<IBBHQQ',b,q)
   if strings[n:strings.find(b'\0',n)]==name.encode():
    assert size==8 and idx!=0;_cache[key]=val;return val
 raise ValueError('captured power-object symbol unavailable')
def _start(pid):
 s=Path('/proc',str(pid),'stat').read_text();return s[s.rfind(')')+2:].split()[19]
def _one(pid,manifest):
 proc=Path('/proc')/str(pid);start=_start(pid);exe=proc.joinpath('exe').resolve();name=exe.name
 assert name in GUI and _hash(exe)==GUI[name],'unsupported native GUI'
 so=B/'liba5_2x_gui.so';expected=next(row['sha256'] for row in manifest['packages']['photo-enhance']['files']
                if row['path']==str(so).lstrip('/'))
 assert hashlib.sha256(so.read_bytes()).hexdigest()==expected,'GUI extension hash drift'
 st=so.stat();base=None
 for line in proc.joinpath('maps').read_text().splitlines():
  a=line.split(maxsplit=5)
  if len(a)==6 and a[5]==str(so) and int(a[2],16)==0 and int(a[4])==st.st_ino:base=int(a[0].split('-')[0],16);break
 assert base is not None,'current extension not mapped'
 fd=os.open(str(proc/'mem'),os.O_RDONLY|os.O_CLOEXEC)
 try:
  ptr=struct.unpack('<Q',os.pread(fd,8,base+_symbol(so,'archway_system_object')))[0]
  assert ptr and ptr%8==0 and ptr<1<<56,'power object not captured'
  v=os.pread(fd,4,ptr+0x3fc4);assert len(v)==4
  # OnGetBootMode is an identical pure ldr at0x3fa0 in both pinned executables.
  mode=struct.unpack('<I',os.pread(fd,4,ptr+0x3fa0))[0]
 finally:os.close(fd)
 assert _start(pid)==start,'GUI generation changed while reading'
 return {'pid':pid,'start_ticks':start,'name':name,'enable':int(v[3]),'shutdown_byte':int(v[0]),'running':int(bool(v[3]) and v[0]==0),'boot_mode':mode}
def read_power_state(base=B,*,pids=None):
 global B
 B=Path(base);boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip();rows=[]
 try:
  m=json.loads((B/'active-packages.json').read_text())
  if pids is None:
   p=subprocess.run(['pidof','dji_gui_on_disp0','dji_gui_on_disp1'],capture_output=True,text=True,timeout=.5);pids=p.stdout.split()
  assert len(pids)==2,'both current native GUI processes required'
  rows=[_one(str(pid),m) for pid in pids];assert len({x['name'] for x in rows})==2
  assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==boot
  on=all(x['enable']==1 and x['running']==1 for x in rows)
  return {'normal_on':on,'known':True,'boot':boot,'mono_ns':time.monotonic_ns(),'guis':rows}
 except (OSError,ValueError,KeyError,AssertionError,struct.error,subprocess.TimeoutExpired) as e:
  return {'normal_on':None,'known':False,'boot':boot,'mono_ns':time.monotonic_ns(),'guis':rows,'reason':str(e)}
if __name__=='__main__':print(json.dumps(read_power_state()))
