"""One bounded Recorder-registration gate for an already requested OEM start."""
from pathlib import Path
import json,os,subprocess,time
BASE=Path('/data/local/a5-2x');RUN=Path('/run/a5-2x')
def boot_clock():return time.clock_gettime(time.CLOCK_BOOTTIME)
def start_ticks(pid):
 s=Path('/proc',str(pid),'stat').read_text();return s[s.rfind(')')+2:].split()[19]
def qmmf_generation(timeout=.5):
 try:
  r=subprocess.run(['pidof','qmmf-server'],capture_output=True,text=True,timeout=timeout);p=r.stdout.split()
  if len(p)!=1:return None
  if Path('/proc',p[0],'exe').resolve().name!='qmmf-server':return None
  return {'pid':p[0],'start_ticks':start_ticks(p[0])}
 except(OSError,ValueError,IndexError,subprocess.TimeoutExpired):return None
def log_cursor(path=Path('/blackbox/camera/log/cam.log')):
 try:
  s=path.stat();return {'path':str(path),'dev':s.st_dev,'ino':s.st_ino,'offset':s.st_size}
 except OSError:return None
def atomic_json(p,v):
 p.parent.mkdir(parents=True,exist_ok=True);q=p.with_name(p.name+'.part');q.write_text(json.dumps(v)+'\n');q.replace(p)
def gate(base=BASE,run=RUN,timeout=30,*,clock=boot_clock,sleep=time.sleep,probe=None,generation=qmmf_generation,parent_pid=None,boot_id=None,publish=None):
 base=Path(base);run=Path(run);pid=parent_pid or os.getppid();boot=boot_id or Path('/proc/sys/kernel/random/boot_id').read_text().strip()
 try:owner_start=start_ticks(pid)
 except(OSError,IndexError):owner_start=None
 receipt={'schema':1,'boot_id':boot,'role':'camera','launch_pid':str(pid),'launch_start_ticks':owner_start,'qmmf':generation(),'status':'waiting','realtime_ns':time.time_ns(),'mono_ns':time.monotonic_ns(),'boot_ns':int(clock()*1e9),'log_cursor':log_cursor(),'probe_count':0,'last_rc':None}
 def emit(status,**extra):
  receipt.update(status=status,realtime_ns=time.time_ns(),mono_ns=time.monotonic_ns(),boot_ns=int(clock()*1e9),**extra)
  if publish:publish(dict(receipt))
  else:atomic_json(run/'camera-launch.json',receipt)
 def invoke(left):
  if probe:return probe(min(1.,left))
  try:
   r=subprocess.run([str(base/'qmmf_recorder_ready')],capture_output=True,text=True,timeout=min(1.,left),env={**os.environ,'LD_PRELOAD':''})
   return r.returncode,(r.stdout+r.stderr)[-350:]
  except(OSError,subprocess.TimeoutExpired) as e:return -1,type(e).__name__+': '+str(e)[-250:]
 emit('waiting');deadline=clock()+timeout;stable=0;prior=None
 while clock()<deadline:
  left=deadline-clock()
  if left<=0:break
  g=generation(timeout=min(.5,left)) if generation is qmmf_generation else generation()
  left=deadline-clock()
  if left<=0:break
  rc,detail=invoke(left);receipt['probe_count']+=1;receipt['last_rc']=rc;receipt['probe_detail']=detail
  left=deadline-clock()
  if left<=0:break
  after=generation(timeout=min(.5,left)) if generation is qmmf_generation else generation()
  if clock()>=deadline:break
  if rc==0 and g is not None and g==after:
   stable=stable+1 if g==prior else 1;prior=g
   if stable>=2:
    emit('ready',qmmf=g,consecutive_ready=stable)
    # This continues an OEM ExecStart already in progress. A fresh GUI normal-on
    # permission is required separately before any recovery-initiated restart.
    return 0
  else:stable=0;prior=None
  left=deadline-clock()
  if left>0:sleep(min(.2,left))
 emit('deferred_timeout',qmmf=generation(),consecutive_ready=stable,reason='Recorder registration not stably available before bounded deadline')
 return 75
if __name__=='__main__':raise SystemExit(gate())
