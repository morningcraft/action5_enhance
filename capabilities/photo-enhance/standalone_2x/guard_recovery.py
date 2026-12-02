"""Bounded service recovery; clean lifecycle pauses never authorize forced starts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

NATIVE=['qmmf-server','dji_camera3','gui','sub_gui']
TARGETS=['poweroff.target','shutdown.target','reboot.target']

def parse_units(text):
    out={}
    for block in text.strip().split('\n\n'):
        fields=dict(line.split('=',1) for line in block.splitlines() if '=' in line)
        if fields.get('Id'):out[fields['Id']]=fields
    return out

def recover(run,base,notify,timeout=45,*,clock=time.monotonic,sleep=time.sleep,execute=None,replace=os.execv,
            startup_attempt=None,qmmf_generation=None,camera_generation=None):
    run=Path(run);base=Path(base);deadline=clock()+timeout;phase=None
    def call(args,cap=2):
        left=deadline-clock()
        if left<=0:raise RuntimeError('service recovery readiness timeout')
        if execute:return execute(args,timeout=min(cap,left))
        return subprocess.run(args,capture_output=True,text=True,timeout=min(cap,left),cwd=str(base))
    def ids(names):
        p=call(['pidof',*names],.5)
        return sorted(p.stdout.split()) if p.returncode==0 else []
    probe="import os;from guard import NativeCameraStatus,camera_status_ready;c=NativeCameraStatus();os._exit(0 if camera_status_ready(c.update()) else 1)"
    if startup_attempt is None:
        from startup_recovery import attempt_startup_recovery as startup_attempt
    next_startup_check=clock()
    notify('service_rebind_wait',installation='retained',policy='missing services are passive unless a fresh owned startup receipt authorizes one camera recovery')
    while True:
        if phase != 'paused' and clock() >= deadline:
            notify('service_rebind_deferred',service_phase=phase or 'unknown',installation='retained')
            return False
        if (run/'maintenance').exists():return False
        temp=Path('/sys/class/power_supply/battery/temp')
        if temp.exists() and int(temp.read_text())>=650:raise RuntimeError('battery temperature reached 65C')
        try:
            result=call(['systemctl','show',*NATIVE,*TARGETS,'-p','Id','-p','ActiveState','-p','SubState','-p','Result','-p','ExecMainStatus'])
            states=parse_units(result.stdout)
            shutting_down=any(states.get(n,{}).get('ActiveState')=='active' for n in TARGETS)
            native=ids(['dji_camera3','qmmf-server']);guis=ids(['dji_gui_on_disp0','dji_gui_on_disp1'])
            # This firmware also exits status 1 after an explicit clean stop.
            # failed/exit-code cannot distinguish shutdown from a real crash.
            # Never steal lifecycle ownership from USB/Mimo/power controllers.
            paused=(shutting_down or len(native)!=2 or len(guis)!=2 or
                    any(states.get(n+'.service',{}).get('ActiveState') in ('inactive','deactivating','activating') for n in NATIVE))
            next_phase='paused' if paused else 'recovering'
            if next_phase!=phase:
                phase=next_phase;deadline=clock()+timeout
                notify('service_lifecycle_pause' if paused else 'service_lifecycle_resume',states=states,installation='retained')
            # USB/sleep/power ownership remains a passive long-lived state.
            # This is deliberately distinct from an active SDK failure, whose
            # bounded recovery window must end rather than retry forever.
            if phase=='paused':deadline=clock()+timeout
            # One call per recover invocation prevents a clean USB/sleep stop
            # from becoming an event loop.  The helper itself validates the
            # fresh gate receipt, current GUI power, stable QMMF registration
            # and generation budget before it can mutate anything.
            if not shutting_down and clock()>=next_startup_check:
                next_startup_check=clock()+5
                try:
                    if startup_attempt(run,base,notify,execute=execute or subprocess.run):
                        phase='recovering';deadline=clock()+timeout
                except BaseException as error:
                    notify('startup_recovery_deferred',reason='recovery_check_error:'+str(error),installation='retained')
            if shutting_down:sleep(.5);continue
            if len(native)==2 and len(guis)==2:
                from startup_recovery import current_qmmf,current_camera
                runner=(lambda args,**kwargs: execute(args,kwargs['timeout'])) if execute else subprocess.run
                generation=qmmf_generation or current_qmmf
                camera_id=camera_generation or current_camera
                before_generation=generation(runner)
                before_camera=camera_id(runner)
                p=call([sys.executable,'-c',probe],3)
                after_generation=generation(runner)
                after_camera=camera_id(runner)
                if (before_generation is not None and before_generation==after_generation and
                        before_camera is not None and before_camera==after_camera and p.returncode==0 and
                        native==ids(['dji_camera3','qmmf-server']) and guis==ids(['dji_gui_on_disp0','dji_gui_on_disp1'])):
                    for name,value in [('guard-pids.json',native),('gui-pids.json',guis)]:
                        part=run/(name+'.part');part.write_text(json.dumps(value));part.replace(run/name)
                    notify('service_rebind_ready',pids=native,gui_pids=guis,installation='retained')
                    replace(sys.executable,[sys.executable,str(base/'guard.py'),'--boot'])
                    raise RuntimeError('exec unexpectedly returned')
        except subprocess.TimeoutExpired as error:
            notify('service_rebind_probe_timeout',command=error.cmd[:3],installation='retained')
        if phase!='paused' and clock()>=deadline:
            notify('service_rebind_deferred',service_phase=phase or 'unknown',installation='retained')
            return False
        sleep(.5)
