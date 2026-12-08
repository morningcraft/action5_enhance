#!/usr/bin/env python3
"""Camera-local trial guardian. No capture APIs and no external DB writes."""
import json
import ctypes as C
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import select
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'video_lut'))
from video_guard import Publisher as VideoPublisher, RecordingProbe, evaluate as video_evaluate
if (Path(__file__).resolve().parent.parent/'lut_catalog/catalog.py').is_file():
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'lut_catalog'))
    from catalog import resolve_asset
else:
    from lut_catalog import resolve_asset
from catalog_scan_service import CatalogScanner

RUN=Path('/run/a5-2x')
BASE=Path('/data/local/a5-2x')
SYSTEM_RUN=Path('/run/systemd/system')
UNITS=[Path('/run/systemd/system/dji_camera3.service.d/91-a5-2x.conf'),
       Path('/run/systemd/system/qmmf-server.service.d/91-a5-2x.conf')]
GUI_UNITS=[Path('/run/systemd/system/gui.service.d/91-a5-2x.conf'),
           Path('/run/systemd/system/sub_gui.service.d/91-a5-2x.conf')]

PHOTO_LUT = 1 << 0
PHOTO_LUT_DEPENDENTS = (1 << 1) | (1 << 2)
PHOTO_ZOOM = 1 << 3
PHOTO_CROP = 1 << 4
PHOTO_JPEG_RAW = 1 << 5
PHOTO_FEATURES_ALL = (1 << 6) - 1

# The camera ABI exposes [ratio, fov, size].  Keep this a closed contract:
# unknown tuples must not reach the stock-photo LUT processor.
PHOTO_LUT_FORMATS = {
    (0, 0, 4): 1, # L 4:3
    (0, 0, 3): 2, # M 4:3
    (1, 0, 3): 3, # M 16:9
    (1, 0, 4): 4, # L 16:9
}

def read_photo_features(base):
    try:
        fd = os.open(base / 'photo-features', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            data = os.read(fd, 4) if stat.S_ISREG(info.st_mode) and info.st_size == 3 else b''
        finally:
            os.close(fd)
    except OSError:
        return PHOTO_FEATURES_ALL
    if not re.fullmatch(rb'[0-3][0-9a-f]\n', data):
        return PHOTO_FEATURES_ALL
    selected = int(data[:2], 16)
    return selected if selected & PHOTO_LUT else selected & ~PHOTO_LUT_DEPENDENTS

def lifecycle(phase, **fields):
    """Bounded persistent cause record, retained across the recovery reboot."""
    event={'time':time.time(),'monotonic_ns':time.monotonic_ns(),'phase':phase,**fields}
    try:
        for key,path in [('uptime','/proc/uptime'),('battery_temp','/sys/class/power_supply/battery/temp')]:
            try:event[key]=Path(path).read_text().strip()[:80]
            except OSError:pass
        try:event['guard_pids']=json.loads((RUN/'guard-pids.json').read_text())
        except (OSError,ValueError):pass
        part=BASE/'guard-lifecycle.part';part.write_text(json.dumps(event)+'\n')
        with part.open('rb') as src:os.fsync(src.fileno())
        part.replace(BASE/'guard-lifecycle.json')
        journal=BASE/'guard-lifecycle.jsonl'
        prior=journal.read_bytes() if journal.exists() else b''
        if len(prior)>32768:prior=prior[-32768:].split(b'\n',1)[-1]
        part=BASE/'guard-journal.part';part.write_bytes(prior+(json.dumps(event)+'\n').encode())
        with part.open('rb') as src:os.fsync(src.fileno())
        part.replace(journal)
    except OSError as error:
        RUN.mkdir(exist_ok=True);(RUN/'lifecycle-write.error').write_text(str(error))

def valid_asset(lid, visible=True):
    if lid==0:return None
    if not 0<lid<=0xffffffff:raise ValueError('LUT catalog ID range')
    return resolve_asset(lid,base=str(BASE),visible=visible,verify=True)

def command(*args):
    return subprocess.run(args,capture_output=True,text=True,timeout=35)

def pids():
    r=command('pidof','dji_camera3','qmmf-server')
    return sorted(r.stdout.split()) if r.returncode==0 else []

def camera_status_ready(state):
    """A valid connection in video must not require still-only getters.

    Eligibility remains the separate narrow photo-format gate. Other healthy
    modes safely bypass photo processing instead of uninstalling the package.
    """
    rc=state.get('rc',[]) if isinstance(state,dict) else []
    mode=state.get('mode') if isinstance(state,dict) else None
    if len(rc)<3 or rc[0]!=0 or type(mode) is not int or not 0<=mode<0x7fffffff:
        return False
    return mode!=5 or rc[1:3]==[0,0]

def preserve_install_on_startup_failure():
    """An SDK readiness timeout is not permission to uninstall an accepted app."""
    return ((RUN/'enabled').exists() and
            not (BASE/'liveview-lut.trial').exists() and
            not (BASE/'photo-lut.trial').exists())

class NativeCameraStatus:
    def __init__(self):
        self.lib=C.CDLL('libdcam_camera_service_client.so')
        for name,args,result in [
            ('camera_manager_create',[C.c_void_p,C.c_void_p],C.c_int),
            ('camera_manager_connect_camera',[C.c_void_p,C.c_int,C.POINTER(C.c_void_p)],C.c_int),
            ('camera_manager_destroy',[C.c_void_p],None),
            ('camera_get_mode_profile',[C.c_void_p,C.POINTER(C.c_int32)],C.c_int),
            ('camera_get_picture_format',[C.c_void_p,C.c_void_p],C.c_int),
            ('camera_get_picture_storage_format',[C.c_void_p,C.POINTER(C.c_int32)],C.c_int),
            ('camera_get_burst_param',[C.c_void_p,C.c_void_p],C.c_int),
            ('camera_get_digital_effect',[C.c_void_p,C.c_void_p],C.c_int),
            ('camera_get_video_format',[C.c_void_p,C.c_void_p],C.c_int),
            ('camera_get_record_state',[C.c_void_p,C.c_void_p],C.c_int)]:
            f=getattr(self.lib,name);f.argtypes=args;f.restype=result
        self.callback=C.CFUNCTYPE(None,C.c_void_p)(lambda unused:None)
        self.context=(C.c_uint64*2)(0,C.cast(self.callback,C.c_void_p).value)
        self.listener=C.create_string_buffer(512)
        rc=self.lib.camera_manager_create(self.context,self.listener)
        self.manager=C.c_void_p.from_buffer(self.listener).value
        if rc or not self.manager:raise RuntimeError('camera status manager unavailable: rc=%s manager=%s'%(rc,self.manager))
        self.device=C.c_void_p()
        rc=self.lib.camera_manager_connect_camera(self.manager,0,C.byref(self.device))
        if rc or not self.device.value:
            self.lib.camera_manager_destroy(self.manager);self.manager=None
            raise RuntimeError('camera status connection unavailable')
        self.last=None
        self.photo_mode=None
        self.photo_strength=60
        self.photo_features=read_photo_features(BASE)
        self.video=VideoPublisher(BASE,RUN,resolve_asset);self.record_probe=RecordingProbe()

    def update(self):
        mode=C.c_int32(-1);fmt=C.create_string_buffer(12);storage=C.c_int32(-1)
        a=self.lib.camera_get_mode_profile(self.device,C.byref(mode))
        photo=a==0 and mode.value==5
        b=c=-1015;d=-1;burst_ms=0;burst_count=1
        if photo:
            b=self.lib.camera_get_picture_format(self.device,fmt)
            c=self.lib.camera_get_picture_storage_format(self.device,C.byref(storage))
            burst=C.create_string_buffer(128)
            d=self.lib.camera_get_burst_param(self.device,burst)
            burst_ms=int.from_bytes(burst.raw[:4],'little');burst_count=burst.raw[4]
        # Public C ABI is flat CameraPictureFormat: u32 ratio@0, fov@4,
        # size@8.  It is not the C++ parcel wrapper previously read at +8.
        fields=list((C.c_uint32*3).from_buffer(fmt))
        effect=(C.c_ubyte*1)();video_format=(C.c_ubyte*5)();record=C.c_int32(-1)
        erc=self.lib.camera_get_digital_effect(self.device,effect)
        vrc=self.lib.camera_get_video_format(self.device,video_format)
        rrc=self.lib.camera_get_record_state(self.device,C.byref(record))
        fd_open=self.record_probe.open(pids())
        backend=(BASE/'video-lut.enabled').exists()
        video=video_evaluate(mode.value,effect[0] if erc==0 else -1,bytes(video_format),rrc,record.value,backend,fd_open,erc==0 and vrc==0 and rrc==0)
        # Both native formats produce the L JPEG path. Leave the parallel
        # DNG writer alone and keep JPEG+RAW limited to normal single shots.
        single_shot=d==0 and (burst_ms,burst_count)==(0,1)
        # A 1x LUT frame is 8000x4512 and takes ~0.5 s end-to-end, longer than
        # the fastest native L burst interval; only 2x (4000x2256) has enough
        # headroom for the same-format LUT in every burst profile.
        try: zoom_2x=(RUN/'zoom').read_text().strip()=='2'
        except OSError: zoom_2x=False
        jpeg_output=storage.value==1 or (storage.value==2 and single_shot and
                                         bool(self.photo_features & PHOTO_JPEG_RAW))
        # 2x is a stock L-path crop.  L 4:3 and L 16:9 share the same
        # single-shot JPEG path; the native side picks the matching geometry
        # from the observed input size.  Extra crops (1:1/2.39:1) remain an
        # L 4:3-only feature and are deliberately not broadened here.
        # 2x follows the native L burst profiles on both L4:3 and L16:9.
        # The existing single-pending design is retained; the 4:3 four-profile
        # matrix (20/20) is the reference.  1:1/2.39 keep their historical menu
        # availability from any normal photo format; the GUI switches the
        # stock format to L4:3 before applying them.
        eligible=(a==0 and b==0 and c==0 and mode.value==5 and jpeg_output and
                  fields in ([0,0,4],[1,0,4]))
        crop_supported = (photo and b==0 and c==0 and single_shot and
                          jpeg_output and bool(self.photo_features & PHOTO_CROP))
        photo_lut_format=PHOTO_LUT_FORMATS.get(tuple(fields),0) if (photo and b==0 and c==0 and jpeg_output and (single_shot or zoom_2x)) else 0
        lut_supported=bool(photo_lut_format) and bool(self.photo_features & PHOTO_LUT)
        current={'mode':mode.value,'picture_format':fields,'storage':storage.value,
                 'eligible':eligible,'burst':[burst_ms,burst_count],
                 'liveview_lut_disabled':(BASE/'liveview-lut.disabled').exists(),
                 'photo_features':self.photo_features,
                 # Retain the boolean for old consumers; new consumers use
                 # the code to select the matching stock JPEG geometry.
                 'lut_supported':lut_supported,'photo_lut_format':photo_lut_format,'rc':[a,b,c,d],
                 'video':video}
        if current!=self.last:
            (RUN/'eligible.part').write_text('1\n' if eligible else '0\n')
            (RUN/'eligible.part').replace(RUN/'eligible')
            crop_state = 2 if crop_supported and eligible else int(crop_supported)
            (RUN/'photo-crop.supported.part').write_text(f'{crop_state}\n')
            (RUN/'photo-crop.supported.part').replace(RUN/'photo-crop.supported')
            (RUN/'camera-status.part').write_text(json.dumps(current));(RUN/'camera-status.part').replace(RUN/'camera-status.json')
            self.last=current
        if ((photo or self.photo_mode is not False) and
                (not eligible or not (self.photo_features & PHOTO_ZOOM)) and (RUN/'zoom').read_text()!='1\n'):
            (RUN/'zoom').write_text('1\n')
        if photo and self.photo_features & PHOTO_LUT:
            self.update_photo_lut(current['lut_supported'],current['photo_lut_format'])
        elif photo or self.photo_mode is not photo:
            # A feature-mask change while remaining in photo mode must not
            # leave an earlier active LUT/format visible to a C consumer.
            self.publish_photo_lut(False,0,self.photo_strength,{'id':0,'available':True},0)
        self.photo_mode=photo
        self.video.publish(current,video)
        return current

    def update_photo_lut(self,supported,format_code):
        try:
            values=(BASE/'photo-lut.setting').read_text().split()
            if len(values)!=2:raise ValueError('LUT setting fields')
            lid,strength=map(int,values)
            if not 0<=lid<=0xffffffff or strength not in range(0,101,10):raise ValueError('LUT setting range')
        except (OSError,ValueError):lid,strength=0,60
        self.photo_strength=strength
        active=lid if supported and not (RUN/'photo-lut.error').exists() else 0
        resource={'id':lid,'available':True}
        if active:
            try:
                asset=valid_asset(active);resource.update(name=asset['name'],sha256=asset['sha256'])
            except (OSError,ValueError) as error:
                active=0;resource.update(available=False,error=str(error))
        self.publish_photo_lut(supported,active,strength,resource,format_code)

    def publish_photo_lut(self,supported,active,strength,resource,format_code):
        resource_path=RUN/'lut-resource-status.json';text=json.dumps(resource)
        if not resource_path.exists() or resource_path.read_text()!=text:resource_path.write_text(text)
        # Each state atom is individually atomic.  The numeric format is a
        # fresh contract, while the supported boolean remains ABI-compatible.
        for name,value in [('photo-lut.supported','1\n' if supported else '0\n'),
                           ('photo-lut.format',f'{format_code if supported else 0}\n'),
                           ('photo-lut.active',f'{active} {strength}\n')]:
            p=RUN/name
            if not p.exists() or p.read_text()!=value:
                stage=RUN/(name+'.part');stage.write_text(value);stage.replace(p)

    def close(self):
        if self.manager:self.lib.camera_manager_destroy(self.manager);self.manager=None

from guard_status import StatusClient as CameraStatus

def serve_lut_requests(camera):
    for req in RUN.glob('photo-lut.request.*'):
        token=req.name.removeprefix('photo-lut.request.')
        if not token.isdecimal():continue
        reply=RUN/('photo-lut.reply.'+token)
        if reply.exists():continue
        lid,strength,format_code=0,60,0
        try:
            if time.time()-req.stat().st_mtime>1:continue
            fields=req.read_text().split()
            if len(fields)!=2:raise ValueError('LUT request fields')
            wanted,pct=map(int,fields)
            if not 0<=wanted<=0xffffffff or pct not in range(0,101,10):raise ValueError('LUT request range')
            status=camera.update()
            format_code=status.get('photo_lut_format',0) if status['lut_supported'] else 0
            if status['lut_supported'] and wanted and not (RUN/'photo-lut.error').exists():
                valid_asset(wanted,visible=False) # resource pinned before any menu/source changes
                lid,strength=wanted,pct
        except (OSError,ValueError) as error:
            (RUN/'photo-lut.error').write_text(str(error))
        if req.exists():
            # Requests remain the legacy "id strength" pair.  The reply pins
            # the just-read live format so the C path never infers geometry
            # from an older mode, including when the desired id is zero.
            part=RUN/('photo-lut.reply.'+token+'.part');part.write_text(f'{lid} {strength} {format_code}\n');part.replace(reply)

def safe_command(errors,*args):
    try:
        r=command(*args)
        if r.returncode:errors.append(' '.join(args)+': '+(r.stderr or r.stdout)[-400:])
    except BaseException as error:errors.append(' '.join(args)+': '+str(error))

def rollback(reason, retain_install=False):
    # In protocol 2 the Foundation installer alone owns persistent unit files.
    # Clear photo admission; stock launches remain available through Foundation.
    errors=[]
    for name in ('enabled','metadata-enabled','preview-enabled'):
        (RUN/name).unlink(missing_ok=True)
    (RUN/'zoom').write_text('1\n')
    lifecycle('photo_fallback', reason=reason)
    (RUN/'rollback-reason.json').write_text(json.dumps({'reason':reason,'time':time.time(),
        'installation_retained':True}))
    # A native shutdown or disconnected GUI is never authority to restart.
    try:
        from startup_power_state import read_power_state
        if read_power_state(BASE).get('normal_on') is not True:
            return
    except (OSError, ValueError):
        return
    safe_command(errors,'systemctl','stop','sub_gui','gui','dji_camera3','qmmf-server')
    for service in ('qmmf-server','dji_camera3','gui','sub_gui'):
        safe_command(errors,'systemctl','start',service)
    if errors:lifecycle('photo_fallback_restart_errors',errors=errors)


def rollback_gui(reason):
    rollback(reason)

def recover_preview_only():
    failure=RUN/'liveview-lut.error'
    if failure.exists() and not (BASE/'liveview-lut.disabled').exists():
        reason=failure.read_text()[:512]
        lifecycle('preview_disabled',reason=reason)
        (BASE/'liveview-lut.disabled').write_text(reason+'\n')
        (RUN/'liveview-recovery.json').write_text(json.dumps({'time':time.time(),'phase':'preview_disabled','reason':reason,'photo_and_2x':'preserved'}))
        return True
    return False

def rebind_services(reason, timeout=45):
    from guard_recovery import recover
    lifecycle('service_rebind_requested',reason=reason)
    return recover(RUN,BASE,lifecycle,timeout)


def main():
    if '--rollback' in sys.argv:
        # This CLI is a separate process from the --boot watcher. Stop that
        # watcher first so it cannot start a second concurrent recovery.
        RUN.mkdir(mode=0o700,exist_ok=True);(RUN/'maintenance').touch()
        command('systemctl','stop','a5-2x-watch','a5-2x-trial-guard')
        rollback('explicit trial rollback');return
    initial=[] if '--boot' in sys.argv else json.loads((RUN/'guard-pids.json').read_text())
    if '--boot' in sys.argv:
        if not (RUN/'enabled').exists():
            rollback('boot preparation disabled the candidate');return
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            initial=pids()
            guis=sorted(command('pidof','dji_gui_on_disp0','dji_gui_on_disp1').stdout.split())
            if len(initial)==2 and len(guis)==2:break
            time.sleep(.5)
        else:
            if preserve_install_on_startup_failure():
                rebind_services('boot camera/GUI processes temporarily unavailable');return
            rollback('boot camera/GUI processes missing');return
        (RUN/'guard-pids.json').write_text(json.dumps(initial))
        (RUN/'gui-pids.json').write_text(json.dumps(guis))
        time.sleep(6) # stock services are Type=simple; PID precedes Binder readiness
    camera=None;notify=-1;scanner=None
    try:
        # Type=simple only proves a PID exists. Cold startup must wait for a
        # usable read-only Binder connection before arming strict PID checks.
        # Media recovery and cold codec setup can outlast a simple PID start.
        # Keep a bounded diagnostic window before declaring SDK startup bad.
        deadline=time.monotonic()+120;attempts=0
        while True:
            try:
                camera=CameraStatus();state=camera.update()
                if not camera_status_ready(state):raise RuntimeError('camera status not ready: '+str(state['rc']))
                break
            except RuntimeError as error:
                if camera:camera.close();camera=None
                attempts+=1
                if '--boot' not in sys.argv:raise
                if time.monotonic()>=deadline:
                    if preserve_install_on_startup_failure():
                        lifecycle('boot_status_deferred',attempts=attempts,reason=str(error),installation='retained')
                        (RUN/'watch-unavailable.json').write_text(json.dumps({'time':time.time(),'reason':str(error),'installation_retained':True}))
                        # A status timeout is not itself authority to restart.
                        # The single recovery entry checks a fresh gate receipt,
                        # current OEM GUI power and QMMF registration; otherwise
                        # it returns deferred.  Do not create an endless retry
                        # guardian after a cold boot/USB lifecycle transition.
                        rebind_services('boot SDK status deferred');return
                    raise
                lifecycle('boot_status_retry',attempt=attempts,reason=str(error));time.sleep(1)
        if '--boot' in sys.argv:
            initial=pids();guis=sorted(command('pidof','dji_gui_on_disp0','dji_gui_on_disp1').stdout.split())
            if len(initial)!=2 or len(guis)!=2:raise RuntimeError('services missing after status readiness')
            (RUN/'guard-pids.json').write_text(json.dumps(initial));(RUN/'gui-pids.json').write_text(json.dumps(guis))
        lifecycle('watch_ready',pids=initial,attempts=attempts)
        (RUN/'watch-unavailable.json').unlink(missing_ok=True)
        scanner=CatalogScanner(BASE,RUN)
        libc=C.CDLL(None,use_errno=True)
        libc.inotify_init1.argtypes=[C.c_int];libc.inotify_init1.restype=C.c_int
        libc.inotify_add_watch.argtypes=[C.c_int,C.c_char_p,C.c_uint32];libc.inotify_add_watch.restype=C.c_int
        notify=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
        if notify<0 or libc.inotify_add_watch(notify,os.fsencode(RUN),0x80)<0:raise RuntimeError('local LUT status notification unavailable')
        while not (RUN/'maintenance').exists():
            actual_pids=pids()
            if actual_pids!=initial:
                details={}
                for pid in initial:
                    proc=Path('/proc')/pid
                    try:details[pid]={'comm':(proc/'comm').read_text().strip(),'stat':(proc/'stat').read_text()[:800]}
                    except OSError as error:details[pid]={'error':str(error)}
                try:
                    state=subprocess.run(['systemctl','show','dji_camera3','qmmf-server',
                        '-p','ActiveState','-p','SubState','-p','ExecMainCode','-p','ExecMainStatus','-p','Result'],
                        capture_output=True,text=True,timeout=2).stdout[-2000:]
                except (OSError,subprocess.TimeoutExpired) as error:state=str(error)
                lifecycle('service_pid_change_observed',expected=initial,actual=actual_pids,
                          previous_processes=details,service_state=state)
                if camera:camera.close();camera=None
                if not rebind_services('camera service PID changed'):return
            if not (RUN/'enabled').exists():raise RuntimeError('processing disarmed')
            temp=Path('/sys/class/power_supply/battery/temp')
            if temp.exists() and int(temp.read_text())>=650:raise RuntimeError('battery temperature reached 65C')
            job=RUN/'pending.job'
            if job.exists() and time.time()-job.stat().st_mtime>10:raise RuntimeError('unconsumed capture job exceeded 10s')
            # A preview-only failure must not interrupt a photo.
            recover_preview_only()
            try:status=camera.update()
            except RuntimeError as error:
                camera.close();camera=None
                lifecycle('sdk_status_unavailable',reason=str(error))
                if not rebind_services('SDK status unavailable'):return
                continue
            gui=RUN/'gui-pids.json'
            if gui.exists():
                expected=json.loads(gui.read_text())
                actual=sorted(command('pidof','dji_gui_on_disp0','dji_gui_on_disp1').stdout.split())
                if actual!=expected:
                    if camera:camera.close();camera=None
                    if not rebind_services('GUI service PID changed'):return
            fresh_request=False
            if (status['rc'][0]==0 and status['mode']==5) or job.exists():
                try:serve_lut_requests(camera)
                except RuntimeError as error:
                    camera.close();camera=None
                    lifecycle('sdk_capture_status_unavailable',reason=str(error))
                    if not rebind_services('SDK capture status unavailable'):return
                    continue
                for req in RUN.glob('photo-lut.request.*'):
                    try:fresh_request|=time.time()-req.stat().st_mtime<1.25
                    except FileNotFoundError:pass
            scanner.tick(capture_busy=job.exists() or fresh_request)
            ready,_,_=select.select([notify],[],[],.25)
            if ready:
                try:os.read(notify,65536)
                except BlockingIOError:pass
    except BaseException as error:
        # A dead backend may block its destructor. The exiting guard's Binder
        # process death releases this read-only status client automatically.
        if camera:camera.close();camera=None
        if scanner:scanner.close();scanner=None
        rollback(str(error))
        raise
    finally:
        if notify>=0:os.close(notify)
        if scanner:scanner.close()
        if camera:camera.close()

if __name__=='__main__':main()
