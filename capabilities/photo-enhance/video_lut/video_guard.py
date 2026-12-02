"""Pure, fail-closed video LUT policy; no camera API or deployment work."""
import json,os,time
from pathlib import Path

PROFILES={0:1,63:1,60:3,61:2}
def parse_setting(text):
 try:
  parts=text.split()
  if len(parts)!=2:return (0,60)
  lid,pct=map(int,parts)
  return (lid,pct) if 0<=lid<=0xffffffff and pct in range(20,101,20) else (0,60)
 except (TypeError,ValueError):return (0,60)
def evaluate(mode,effect,video_format,record_rc,record_state,backend,fd_open=False,rc_ok=True):
 """Return the video_runtime.h four integers plus decoded metadata."""
 valid=rc_ok and isinstance(video_format,(bytes,bytearray)) and len(video_format)==5
 effect=effect if isinstance(effect,int) and 0<=effect<=255 else -1
 profile=PROFILES.get(effect,0) if valid else 0
 resolution=video_format[0] if valid else -1;fps=video_format[1] if valid else -1
 normal=mode==1; standard=profile==1
 allowed=effect in (0,63) and resolution in (0x10,0x0a)
 rate_allowed=fps==3  # 4K60 short clips passed, combined long recording failed.
 # Capability is stable during a clip.  `recording` is the separate write
 # lock consumed by video_runtime.h; dropping support here would turn an
 # already-active native LUT off halfway through a recording.
 supported=bool(backend and normal and standard and rate_allowed and allowed and record_rc==0)
 recording=bool(normal and record_rc==0 and record_state in (0,1,2) or fd_open)
 return {'mode':1 if normal else 0,'profile':profile,'supported':int(supported),'recording':int(recording),'resolution':resolution,'fps':fps,'valid':valid}
class RecordingProbe:
 def __init__(self,interval=.25):self.interval=interval;self.when=0;self.value=False
 def open(self,pids):
  now=time.monotonic()
  if now-self.when<self.interval:return self.value
  self.when=now;self.value=False
  for pid in pids:
   try:
    for fd in (Path('/proc')/str(pid)/'fd').iterdir():
     try:
      target=os.readlink(fd).lower()
      if target.endswith(('.mp4','.trinf')):self.value=True;return True
     except OSError:pass
   except OSError:pass
  return False
class Publisher:
 def __init__(self,base,run,resolve):self.base=Path(base);self.run=Path(run);self.resolve=resolve;self.key=None;self.asset=None;self.last={}
 def publish(self,status,context):
  self._restore_orphan_cpu()
  setting=parse_setting((self.base/'video-lut.setting').read_text() if (self.base/'video-lut.setting').exists() else '')
  gen=self._generation();key=(setting,gen,context['profile'],context['supported'])
  if key!=self.key:
   self.key=key;self.asset=None
   if setting[0] and context['supported'] and context['profile']==1:
    try:
     asset=self.resolve(setting[0],base=str(self.base),visible=True,verify=True)
     if asset.get('video_input_profile')=='standard_rgb':self.asset=asset
    except (OSError,ValueError):pass
  active=setting if self.asset and context['supported'] else (0,60)
  self._atomic('video-lut.context','%u %u %u %u\n'%(context['mode'],context['profile'],context['supported'],context['recording']))
  self._atomic('video-lut.active','%u %u\n'%active)
  return active
 def _restore_orphan_cpu(self):
  lease=self.run/'video-cpu7.lease'
  try:
   pid,prior=map(int,lease.read_text().split());assert pid>1 and prior==0
   try:os.kill(pid,0);return
   except ProcessLookupError:pass
   Path('/sys/devices/system/cpu/cpu7/online').write_text('0\n');lease.unlink()
  except (OSError,ValueError,AssertionError):pass
 def _generation(self):
  try:return json.loads((self.base/'lut-catalog.json').read_text()).get('generation',0)
  except (OSError,ValueError):return 0
 def _atomic(self,name,text):
  target=self.run/name
  if self.last.get(name)==text and target.exists():return
  try:
   if target.read_text()==text:self.last[name]=text;return
  except OSError:pass
  part=self.run/(name+'.part');part.write_text(text);part.replace(target);self.last[name]=text


def wait_camera_ready(seconds=20):
 # Getter readiness, not capture-mode selection. Cold boot can legitimately
 # report a standby profile before GUI chooses video/photo.
 import ctypes as C
 l=C.CDLL('libdcam_camera_service_client.so')
 for n,args in [('camera_manager_create',[C.c_void_p,C.c_void_p]),('camera_manager_connect_camera',[C.c_void_p,C.c_int,C.POINTER(C.c_void_p)]),('camera_get_mode_profile',[C.c_void_p,C.POINTER(C.c_int)])]:
  f=getattr(l,n);f.argtypes=args;f.restype=C.c_int
 cb=C.CFUNCTYPE(None,C.c_void_p)(lambda _:None);ctx=(C.c_uint64*2)(0,C.cast(cb,C.c_void_p).value);listener=C.create_string_buffer(512);dev=C.c_void_p();until=time.monotonic()+seconds
 rc=l.camera_manager_create(ctx,listener);manager=C.c_void_p.from_buffer(listener).value
 if rc or not manager:return False
 while time.monotonic()<until:
  if not dev.value:l.camera_manager_connect_camera(manager,0,C.byref(dev))
  if dev.value:
   mode=C.c_int(-1)
   if l.camera_get_mode_profile(dev,C.byref(mode))==0 and 0<=mode.value<=255:return True
  time.sleep(.2)
 return False

if __name__=='__main__':
 import sys
 if sys.argv[1:]!=['--wait-camera']:raise SystemExit('scope')
 try:ready=wait_camera_ready()
 except Exception:ready=False
 os._exit(0 if ready else 1)
