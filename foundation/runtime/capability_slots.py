"""SD2 Foundation >=0.5 slot manager. No hooks or four-package boot changes.

Third-party code runs only in prewarmed restricted executors. Camera adapters
must use dispatch() after readiness; loading/flush/reload are control-plane work.
"""
import copy
import hashlib
import json
import mmap
import os
from pathlib import Path
import queue
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

from capability_manifest import (ABI, BASE, PROFILE, SLOTS, MAX_ARCHIVE, archive_bytes,
                                 canonical, decode, identifier, validate, REGISTRY, registry)
from capability_crypto import verify
from capability_gui import GuiPageBridge, SCHEMA as GUI_SCHEMA

MAX_BYTES = 16 * 1024 * 1024
MAX_PACKAGES = 8
MAX_CONTROL = 32768
POLICY = 'data/local/a5-2x/foundation/liba5_capability_policy.so'
STATE = 'data/local/a5-2x/active-packages.json'
STATUS = 'run/a5-2x/sdk/status.json'


def owned(root, path, limit, mode=None):
    path = Path(path)
    if path.resolve(strict=True) != path or not path.is_relative_to(root):
        raise ValueError('indirect or outside native runtime path')
    for parent in (path, *path.parents):
        if not parent.is_relative_to(root): break
        info = parent.lstat()
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError('native runtime path is not privately controlled')
        if parent == root: break
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit or (mode is not None and stat.S_IMODE(info.st_mode) != mode):
        raise ValueError('native runtime file type/size/mode differs')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        actual=os.fstat(fd)
        if (actual.st_dev,actual.st_ino)!=(info.st_dev,info.st_ino):raise ValueError('native runtime file replaced during read')
        data=b''
        while len(data)<=limit:
            part=os.read(fd,min(128*1024,limit+1-len(data)))
            if not part:break
            data+=part
        if len(data)>limit:raise ValueError('native runtime file grew beyond limit')
        return data
    finally:os.close(fd)


def directory(root, path):
    path=Path(path)
    if not path.is_relative_to(root):raise ValueError('outside runtime directory')
    for item in reversed((path,*path.parents)):
        if not item.is_relative_to(root):continue
        if not item.exists():item.mkdir(mode=0o700)
        info=item.lstat()
        if (item.resolve()!=item or not stat.S_ISDIR(info.st_mode) or
                info.st_uid!=os.geteuid() or info.st_mode&0o022):
            raise ValueError('unsafe native runtime directory')


def atomic(root, path, data):
    directory(root,path.parent)
    if os.path.lexists(path):owned(root,path,256*1024,0o600)
    fd,tmp=tempfile.mkstemp(prefix='.a5-native-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as file:file.write(data);file.flush();os.fsync(file.fileno())
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class WorkerError(RuntimeError):
    pass


class Executor:
    def __init__(self, folder, doc, payload, policy, startup_seconds):
        self.process=None;self.files=[];self.maps=[];self.buffer=b'';self._resources_closed=False;self._scratch_removed=False;self._close_lock=threading.RLock()
        self.folder=Path(tempfile.mkdtemp(prefix='worker-',dir=folder))
        self.selector=selectors.DefaultSelector()
        try:
            infd,path=tempfile.mkstemp(prefix='input-',dir=self.folder);os.ftruncate(infd,MAX_BYTES)
            self.files.append(infd);self.input=mmap.mmap(infd,MAX_BYTES,access=mmap.ACCESS_WRITE);self.maps.append(self.input)
            readonly=os.open(path,os.O_RDONLY|os.O_NOFOLLOW);self.files.append(readonly)
            outfd,path=tempfile.mkstemp(prefix='output-',dir=self.folder);os.ftruncate(outfd,MAX_BYTES)
            self.files.append(outfd);self.output=mmap.mmap(outfd,MAX_BYTES,access=mmap.ACCESS_READ);self.maps.append(self.output)
            passed=[readonly,outfd];libraries=[]
            for row in doc['files']:
                path=self.folder/Path(row['path']).name;path.write_bytes(payload[row['path']]);path.chmod(0o644)
                fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW);self.files.append(fd);passed.append(fd)
                libraries.append(f'/proc/self/fd/{fd}' if sys.platform.startswith('linux') else str(path))
            script=Path(__file__).with_name('capability_worker.py')
            env={'PATH':'/usr/bin:/bin','LANG':'C','PYTHONNOUSERSITE':'1'}
            self.process=subprocess.Popen([sys.executable,'-I','-B',str(script),str(readonly),str(outfd)],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,
                pass_fds=tuple(passed),start_new_session=True,bufsize=0)
            os.set_blocking(self.process.stdin.fileno(),False);os.set_blocking(self.process.stdout.fileno(),False)
            self.selector.register(self.process.stdout,selectors.EVENT_READ)
            response=self.exchange({'id':doc['id'],'version':doc['version'],'slots':doc['sdk']['slots'],
                'libraries':libraries,'policy':str(policy),'parent_pid':os.getpid(),'gui_model':doc['sdk'].get('gui_model')},time.monotonic()+startup_seconds)
            if response.get('ready') is not True or response.get('slots')!=sorted(doc['sdk']['slots']):
                raise WorkerError(response.get('error','native worker did not become ready'))
            self.policy=response['policy']
        except BaseException:
            self.close();raise

    def exchange(self, packet, deadline):
        data=canonical(packet)
        if len(data)>MAX_CONTROL:raise WorkerError('native control packet exceeds limit')
        at=0
        while at<len(data):
            if time.monotonic()>=deadline:raise TimeoutError('native slot deadline exceeded')
            if self.process.poll() is not None:raise WorkerError('native worker exited')
            try:at+=os.write(self.process.stdin.fileno(),data[at:])
            except BlockingIOError:
                # Control-plane messages are <=PIPE_BUF in normal operation;
                # use a bounded write readiness wait for larger command JSON.
                import select
                select.select([], [self.process.stdin], [], max(0,deadline-time.monotonic()))
        while True:
            if b'\n' in self.buffer:
                line,self.buffer=self.buffer.split(b'\n',1)
                if len(line)>MAX_CONTROL:raise WorkerError('native response exceeded limit')
                response=decode(line)
                if not isinstance(response,dict):raise WorkerError('invalid native response')
                return response
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('native slot deadline exceeded')
            if not self.selector.select(remaining):raise TimeoutError('native slot deadline exceeded')
            chunk=os.read(self.process.stdout.fileno(),4096)
            if not chunk:raise WorkerError('native worker crashed or closed the channel')
            self.buffer+=chunk
            if len(self.buffer)>MAX_CONTROL:raise WorkerError('native response exceeded limit')

    def _wait_for_exit(self, timeout):
        """Reap only the Popen child we created; never infer from a PID alone."""
        try:
            self.process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def _stop(self, timeout, *, require_reaped=True):
        """Kill this worker's session, with an exited-but-unreaped race guard."""
        if self.process is None:return True
        if self.process.poll() is not None:
            self._wait_for_exit(0)
            return True
        try:
            # start_new_session=True makes this PID the process-group leader.
            # While this Popen is live its PID cannot be reused by another child.
            os.killpg(self.process.pid,signal.SIGKILL)
        except (ProcessLookupError,PermissionError) as error:
            # macOS may return EPERM for an already-exited zombie process group.
            # Do not treat that errno as proof: reap our own child first.
            if self._wait_for_exit(timeout):return True
            if isinstance(error,PermissionError):raise
            # A missing group with a live Popen is anomalous. Target only the
            # owned child PID, then require that it is actually reaped.
            self.process.kill()
        if self._wait_for_exit(timeout):return True
        if not require_reaped:return False
        raise TimeoutError('native worker did not exit after termination')

    def abort(self):
        # Dispatch may defer scratch cleanup to the writer, but must not leave
        # a known-live child behind or hide a genuine permission failure.
        with self._close_lock:
            return self._stop(.05,require_reaped=False)

    def _close_resources(self):
        if self._resources_closed:return
        self._resources_closed=True
        for stream in ((self.process.stdin,self.process.stdout) if self.process is not None else ()):
            if stream:
                try:stream.close()
                except OSError:pass
        try:self.selector.close()
        except (OSError,ValueError):pass
        while self.maps:
            mapping=self.maps.pop()
            try:mapping.close()
            except (OSError,ValueError):pass
        while self.files:
            fd=self.files.pop()
            try:os.close(fd)
            except OSError:pass

    def close(self):
        # Failure-only control-plane work. Serialize abort/close so one caller
        # owns poll/kill/reap and private scratch teardown at a time.
        with self._close_lock:
            error=None
            try:self._stop(2)
            except BaseException as caught:error=caught
            finally:self._close_resources()
            # Never remove the private scratch while an unconfirmed worker might
            # still execute from it. A later close can retry termination/reaping.
            if error is None and not self._scratch_removed:
                if self.folder.exists():
                    import shutil
                    shutil.rmtree(self.folder)
                self._scratch_removed=True
            if error is not None:raise error


def jpeg_dimensions(data):
    if len(data)<4 or data[:2]!=b'\xff\xd8' or data[-2:]!=b'\xff\xd9':raise ValueError('slot JPEG is not complete')
    at=2
    while at+4<=len(data):
        if data[at]!=255:raise ValueError('invalid JPEG marker')
        while at<len(data) and data[at]==255:at+=1
        if at>=len(data):break
        marker=data[at];at+=1
        if marker in (0xd9,0xda):break
        if marker==1 or 0xd0<=marker<=0xd7:continue
        if at+2>len(data):break
        length=int.from_bytes(data[at:at+2],'big')
        if length<2 or at+length>len(data):break
        if marker in (0xc0,0xc2) and length>=8 and data[at+2]==8:
            return int.from_bytes(data[at+5:at+7],'big'),int.from_bytes(data[at+3:at+5],'big')
        at+=length
    raise ValueError('slot JPEG dimensions are unavailable')


class SlotManager:
    def __init__(self, root=Path('/'), *, trusted_keys=(), crypto_library=None, failure_limit=3, startup_seconds=2, preview_approval=None):
        self.root=Path(root).resolve(strict=True);self.fixture=self.root!=Path('/')
        if self.fixture:
            spec=decode(owned(self.root,self.root/'.a5-native-fixture.json',4096,0o600))
            if type(spec.get('schema')) is not int or spec['schema']!=1 or spec.get('profile')!=PROFILE or not isinstance(spec.get('boot'),str) or not re.fullmatch(r'[A-Za-z0-9-]{1,64}',spec['boot']):raise ValueError('explicit native fixture required')
            self.boot=spec['boot']
        else:
            if os.geteuid()!=0 or not sys.platform.startswith('linux'):raise ValueError('native camera runtime requires Linux Root')
            self.boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        if failure_limit!=3:raise ValueError('ABI 1 failure limit is fixed at three')
        if not 0<startup_seconds<=2:raise ValueError('invalid worker startup limit')
        self.startup_seconds=startup_seconds;self.trusted_keys=tuple(map(Path,trusted_keys));self.crypto_library=crypto_library
        self.preview_approval=preview_approval
        if preview_approval is not None:
            from preview_session import PreviewApproval
            if not isinstance(preview_approval,PreviewApproval):raise ValueError('signed preview session approval required')
        self.closed=False;self._telemetry_error=None;self.records={};self.executors={};self.enabled=False;self.global_error=None;self.previous={}
        self.gate=threading.Lock();self.ready=threading.Event();self.loader=None
        if len(self.trusted_keys)>8:raise ValueError('too many native trust anchors')
        self.events=queue.Queue(maxsize=64);self.cleanup=queue.SimpleQueue()
        self.writer=None;self.stop_writer=threading.Event();self._last_log={};self._last_summary=0
        self.gui=GuiPageBridge({})
        self._public={'schema':'a5-native-slots/v1','enabled':False,'packages':{}}

    def status(self):return copy.deepcopy(self._public)

    def refresh_status(self):
        # Control plane only: an idle worker may exit before any callback is
        # dispatched. Never present an old loaded receipt as a live worker.
        if not self.gate.acquire(False):return self.status()
        try:
            for package,executor in tuple(self.executors.items()):
                if executor.process.poll() is not None:
                    self._failure(package,'native worker exited outside a callback',severe=True)
            return self.status()
        finally:self.gate.release()

    def _snapshot(self):
        self._public={'schema':'a5-native-slots/v1','boot':self.boot,'enabled':self.enabled,
            'global_error':self.global_error,'telemetry_error':self._telemetry_error,'packages':copy.deepcopy(self.records)}

    def _queue(self, event=None):
        self._snapshot()
        try:self.events.put_nowait((self.status(),event))
        except queue.Full:pass  # Bounded telemetry must never stall a caller.

    def _write(self):
        while not self.stop_writer.is_set() or not self.events.empty() or not self.cleanup.empty():
            while not self.cleanup.empty():
                self.cleanup.get().close()
            try:status,event=self.events.get(timeout=.1)
            except queue.Empty:continue
            try:
                atomic(self.root,self.root/STATUS,canonical(status))
                if event:
                    package,message=event;folder=self.root/'data/local/a5-2x/logs/sdk';directory(self.root,folder)
                    path=folder/(package+'.log');old=owned(self.root,path,16384,0o600) if path.exists() else b''
                    line=canonical({'at':time.time(),'event':message})[:1024]
                    if len(old)+len(line)>16384:
                        prior=folder/(package+'.log.1')
                        if prior.exists():owned(self.root,prior,16384,0o600)
                        atomic(self.root,prior,old);old=b''
                    atomic(self.root,path,old+line)
            except (OSError,ValueError) as error:
                self._telemetry_error=str(error)[:128]
                # Unsafe/unavailable telemetry storage is never followed or
                # treated as evidence that an extension succeeded.
                pass
            finally:self.events.task_done()

    def _state(self):
        state=decode(owned(self.root,self.root/STATE,256*1024,0o600))
        if state.get('protocol')!=2 or state.get('profile')!=PROFILE or not isinstance(state.get('packages'),dict):
            raise ValueError('native active package state differs')
        foundation=state['packages'].get('foundation',{})
        value=foundation.get('version','')
        if not re.fullmatch(r'\d+\.\d+\.\d+',value):raise ValueError('Foundation version is unavailable')
        numbers=tuple(map(int,value.split('.')))
        if numbers<(0,5,0):return state,False
        if numbers>=(0,6,0):raise ValueError('unsupported Foundation native runtime version')
        status=decode(owned(self.root,self.root/'run/a5-2x/foundation-status.json',65536))
        if status!={'protocol':2,'ready':True,'packages':{k:v['version'] for k,v in state['packages'].items()}}:
            raise ValueError('Foundation is not ready for native slots')
        native=self.root/REGISTRY
        state['native']=registry(owned(self.root,native,256*1024,0o600) if os.path.lexists(native) else None,self.fixture)['packages']
        if self.preview_approval is not None:
            versions={name:row.get('version') for name,row in state['packages'].items() if isinstance(row,dict)}
            production=decode(owned(self.root,self.root/'data/local/a5-2x/foundation/native-adapters.json',4096,0o644))
            production_off=(type(production) is dict and set(production)=={'schema','profile','enabled','policy'} and
                type(production['schema']) is int and production['schema']==1 and production['profile']==PROFILE and
                production['enabled'] is False and production['policy']=='offline-only')
            if (versions!=dict(self.preview_approval.cohort) or len(versions)!=len(state['packages']) or not production_off or
                    numbers<(0,5,2) or state['native'] or not self.preview_approval.active(self.boot)):
                raise ValueError('preview session requires the approved cohort, production OFF, no regular native packages and a live boot-bound approval')
            manifest=self.preview_approval.manifest
            state['native']={manifest['id']:{'manifest':manifest,'archive_sha256':self.preview_approval.archive_sha256,'key_sha256':'0'*64}}
        return state,True

    def _approved(self, package, doc, registration):
        if self.preview_approval is not None:
            if not self.preview_approval.active(self.boot) or doc!=self.preview_approval.manifest:raise ValueError('preview approval expired or differs')
            return self.preview_approval.payload,self.preview_approval.archive_sha256
        validate(doc,self.fixture)
        if package!=doc['id']:raise ValueError('native registry identity differs')
        folder=self.root/BASE/package
        archive=owned(self.root,folder/'package.tar.gz',MAX_ARCHIVE,0o600)
        signature=owned(self.root,folder/'package.sig',64,0o600)
        trusted=[]
        for path in self.trusted_keys:
            path=path if path.is_absolute() else self.root/path
            if path.is_relative_to(self.root/BASE):raise ValueError('capability-provided key is not a trust anchor')
            key=owned(self.root,path,4096)
            if hashlib.sha256(key).hexdigest()==registration['key_sha256']:trusted.append(key)
        if not trusted:raise ValueError('native trust anchors are not configured')
        success=False
        for key in trusted:
            try:verify(archive,signature,key,self.crypto_library);success=True;break
            except ValueError:continue
        if not success:raise ValueError('native package is unsigned or signature mismatched')
        if hashlib.sha256(archive).hexdigest()!=registration['archive_sha256']:raise ValueError('native archive differs from ledger')
        signed,payload=archive_bytes(archive,self.fixture)
        if signed!=doc:raise ValueError('installed native manifest differs from signed archive')
        for row in doc['files']:
            data=owned(self.root,self.root/row['path'],8*1024*1024,0o644)
            if hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError('installed native library differs')
        return payload,hashlib.sha256(archive).hexdigest()

    def start(self, *, background=True):
        if self.closed or self.loader is not None or self.ready.is_set():raise RuntimeError('use a new manager for reload')
        def load():
            with self.gate:
                try:
                    state,self.enabled=self._state()
                    if not self.enabled:return  # 0.4.x stays completely untouched.
                    directory(self.root,self.root/'run/a5-2x/sdk/native')
                    prior=self.root/STATUS
                    if prior.exists():
                        old=decode(owned(self.root,prior,256*1024,0o600))
                        if old.get('boot')==self.boot:self.previous=old.get('packages',{})
                    self.writer=threading.Thread(target=self._write,daemon=True);self.writer.start()
                    packages=[(k,v['manifest']) for k,v in state['native'].items()]
                    if len(packages)>MAX_PACKAGES:raise ValueError('native capability count exceeds limit')
                    if packages:
                        policy=self.root/POLICY
                        body=owned(self.root,policy,2*1024*1024,0o644)
                        pin=next((r for r in state['packages']['foundation'].get('files',[]) if r.get('path')==POLICY),{})
                        if pin.get('sha256')!=hashlib.sha256(body).hexdigest() or pin.get('mode')!=0o644:
                            raise ValueError('Foundation worker policy is not pinned')
                        if self.fixture:
                            fixture=decode(owned(self.root,self.root/'.a5-native-fixture.json',4096,0o600))
                            host=fixture.get('host_policy')
                            if host:
                                if set(host)!={'path','sha256'} or host['path']!='run/a5-2x/sdk/fixture-policy.so':raise ValueError('invalid host policy fixture')
                                policy=self.root/host['path'];body=owned(self.root,policy,2*1024*1024,0o644)
                                if hashlib.sha256(body).hexdigest()!=host['sha256']:raise ValueError('host policy fixture differs')

                    for package,doc in sorted(packages):
                        try:identifier(package)
                        except ValueError:
                            self.global_error='invalid native registry id rejected';continue
                        record={'version':doc.get('version') if isinstance(doc.get('version'),str) and len(doc['version'])<=32 else None,'slots':[], 'loaded':False,'fused':False,
                            'failures':0,'calls':0,'successes':0,'last_error':None}
                        self.records[package]=record
                        try:
                            minimum=(0,5,1) if doc['requires']['foundation']=='>=0.5.1,<0.6.0' else (0,5,0)
                            if tuple(map(int,state['packages']['foundation']['version'].split('.')))<minimum:raise ValueError('native extension requires Foundation >=0.5.1')
                            payload,digest=self._approved(package,doc,state['native'][package]);record['gui_model']=doc['sdk'].get('gui_model');record['slots']=doc['sdk']['slots'];record['archive_sha256']=digest
                            old=self.previous.get(package,{})
                            if old.get('fused') and old.get('archive_sha256')==digest:
                                record.update(fused=True,last_error='package remains fused in this boot');continue
                            executor=Executor(self.root/'run/a5-2x/sdk/native',doc,payload,policy,self.startup_seconds)
                            self.executors[package]=executor;record.update(loaded=True,policy=executor.policy)
                        except Exception as error:
                            record['last_error']=str(error)[:256]
                            if isinstance(error,(TimeoutError,WorkerError)):record['fused']=True
                        self._queue((package,'loaded' if record['loaded'] else 'load rejected: '+str(record['last_error'])))
                    self.gui=GuiPageBridge({k:r['archive_sha256'] for k,r in self.records.items() if r.get('gui_model')})
                except Exception as error:
                    self.global_error=str(error)[:256]
                finally:
                    if self.writer:self._queue()
                    else:self._snapshot()
                    self.ready.set()
        if background:
            self.loader=threading.Thread(target=load,daemon=True);self.loader.start()
        else:load()
        return self.status()

    def wait_ready(self,timeout=20):
        if not self.ready.wait(timeout):raise TimeoutError('native manager startup is incomplete')
        return self.status()

    def _failure(self, package, error, severe=False):
        record=self.records[package];record['failures']+=1;record['last_error']=str(error)[:256]
        if severe or record['failures']>=3:
            record.update(fused=True,loaded=False)
            if package in self.gui.bindings:self.gui.remove(package)
            executor=self.executors.pop(package,None)
            if executor:
                executor.abort();self.cleanup.put(executor)
        prior=self._last_log.get(package,('',0,False));now=time.monotonic()
        if record['fused']!=prior[2] or record['last_error']!=prior[0] or now-prior[1]>=1:
            self._last_log[package]=(record['last_error'],now,record['fused'])
            self._queue((package,record['last_error']))
        else:self._snapshot()

    def dispatch(self, slot, request):
        # Caller retains its original object/buffer on every fallback. No load,
        # filesystem telemetry or waiting for another call occurs on this path.
        original=request.get('data') if isinstance(request,dict) else None
        if slot=='photo-geometry' and isinstance(request,dict):
            original=copy.deepcopy(request.get('stock',{'abi':1,'x':0,'y':0,'width':request.get('width'),'height':request.get('height')}))
        if slot=='device-command' and isinstance(request,dict):original=copy.deepcopy(request.get('stock_result'))
        def fallback(reason):return {'applied':False,'fallback':True,'reason':reason,'value':original}
        if self.preview_approval is not None and (slot!='preview-frame' or not self.preview_approval.active(self.boot)):return fallback('preview-only session is inactive or this slot is forbidden')
        if slot not in SLOTS:return fallback('unknown slot')
        if self.closed or not self.ready.is_set() or not self.enabled:return fallback('native runtime not ready or disabled')
        if not self.gate.acquire(False):return fallback('native dispatch busy')
        started=time.monotonic();deadline=started+(20 if slot=='gui-page' and isinstance(request.get('gui_model'),dict) and request['gui_model'].get('kind')=='event' else SLOTS[slot][2])/1000
        applied=[];current=original
        try:
            packet={k:v for k,v in request.items() if k in {'width','height','mode','capacity','pixel_format','metadata','name','input','package_id','gui_model'}};packet['slot']=slot
            package_filter=packet.get('package_id') if slot in ('gui-page','device-command') else None
            if package_filter is not None:identifier(package_filter)
            if slot in ('jpeg-return','preview-frame','photo-geometry'):
                w,h=packet.get('width'),packet.get('height')
                if type(w) is not int or type(h) is not int or not 0<w<=8192 or not 0<h<=6144:return fallback('invalid source dimensions')
            if slot in ('jpeg-return','preview-frame'):
                if type(current) is not bytes or not 0<len(current)<=MAX_BYTES:return fallback('invalid source buffer')
                capacity=packet.get('capacity',MAX_BYTES)
                if type(capacity) is not int or not 0<=capacity<=MAX_BYTES:return fallback('invalid output capacity')
                packet['capacity']=capacity;packet['size']=len(current);packet.pop('data',None)
                if slot=='preview-frame':
                    fmt=packet.get('pixel_format');expected=w*h*4 if fmt==2 else w*h*3//2
                    if fmt not in (1,2) or (fmt==1 and (w%2 or h%2)) or len(current)!=expected:return fallback('invalid preview layout')
                else:
                    if jpeg_dimensions(current)!=(w,h):return fallback('source JPEG dimensions differ')
                    meta=packet.get('metadata')
                    if meta is not None and (not isinstance(meta,str) or len(meta.encode())>16384):return fallback('invalid JPEG metadata')
            elif slot=='photo-geometry':
                if type(packet.get('mode')) is not int or packet['mode'] not in (0,1,2,3):return fallback('invalid geometry mode')
                packet.pop('stock',None)
            elif slot=='device-command':
                if not isinstance(packet.get('name'),str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,63}',packet['name']):return fallback('invalid device command')
                packet['input']=json.dumps(packet.get('input',{}),separators=(',',':'),ensure_ascii=False,allow_nan=False)
                if len(packet['input'].encode())>16384:return fallback('command input exceeds limit')
                packet.pop('stock_result',None)
            if slot=='gui-page' and 'gui_model' in packet:
                model_request=packet['gui_model']
                if not package_filter or not isinstance(model_request,dict) or model_request.get('schema')!=GUI_SCHEMA:return fallback('invalid GUI model request')
                if not self.records.get(package_filter,{}).get('gui_model'):return fallback('GUI model extension is unavailable')
                if model_request.get('kind')=='init':
                    if set(model_request)!={'schema','kind'}:return fallback('invalid GUI initialization')
                elif model_request.get('kind')=='event':
                    required={'schema','kind','page_id','control_id','event','revision','generation'}
                    if set(model_request)-{'value'}!=required or type(model_request['revision']) is not int or not isinstance(model_request['generation'],str):return fallback('invalid GUI event')
                    packet['gui_model']=self.gui.event_request(package_filter,model_request['page_id'],model_request['control_id'],model_request['event'],model_request.get('value'),model_request['revision'],model_request['generation'])
                else:return fallback('unknown GUI model action')
            if len(canonical(packet))>MAX_CONTROL:return fallback('slot request exceeds control protocol budget')
            for package,record in sorted(self.records.items()):
                if not record['loaded'] or record['fused'] or slot not in record['slots'] or (package_filter is not None and package!=package_filter):continue
                if time.monotonic()>=deadline:return fallback('aggregate slot budget exhausted')
                executor=self.executors[package];record['calls']+=1
                if slot in ('jpeg-return','preview-frame'):
                    executor.input[:len(current)]=current;packet['size']=len(current)
                if slot=='gui-page':packet={**({'gui_model':packet['gui_model']} if 'gui_model' in packet else {}),'slot':slot,'package_id':package}
                try:
                    reply=executor.exchange(packet,deadline)
                    if type(reply.get('rc')) is not int:raise WorkerError('invalid native return code')
                    if reply['rc']!=0:
                        self._failure(package,'native slot returned '+str(reply['rc'])+': '+str(reply.get('error','')))
                        return fallback('native slot error')
                    result=reply['value']
                    if slot in ('jpeg-return','preview-frame'):
                        count=result.get('size')
                        if type(count) is not int or not 0<=count<=packet['capacity']:raise WorkerError('native output exceeds capacity')
                        if count:
                            value=executor.output[:count]
                            if slot=='preview-frame' and count!=len(current):raise WorkerError('native preview size changed')
                            if slot=='jpeg-return' and jpeg_dimensions(value)!=(w,h):raise WorkerError('native JPEG dimensions changed')
                            current=value;applied.append(package)
                    elif slot=='photo-geometry':
                        if (set(result)!={'abi','x','y','width','height'} or result['abi']!=1 or
                                any(type(v) is not int for v in result.values()) or
                                not 0<result['width']<=w or not 0<result['height']<=h or
                                not 0<=result['x']<=w-result['width'] or not 0<=result['y']<=h-result['height']):
                            raise WorkerError('native geometry is out of bounds')
                        current=result;applied.append(package)
                    elif slot=='device-command':
                        if len(result['json'].encode())>16384:raise WorkerError('native command response exceeds limit')
                        current=decode(result['json'])
                        if not isinstance(current,dict):raise WorkerError('native command must return a JSON object')
                        applied.append(package)
                    else:
                        if 'gui_model' in packet:
                            try:current=self.gui.mount(package,result['model'],packet['gui_model'].get('revision'),deadline=deadline)
                            except (ValueError,KeyError,TypeError) as error:raise WorkerError('invalid GUI model reply: '+str(error)) from error
                        else:current=result
                        applied.append(package)
                    record.update(failures=0,last_error=None);record['successes']+=1
                except Exception as error:
                    self._failure(package,error,severe=isinstance(error,(TimeoutError,WorkerError,BrokenPipeError)))
                    return fallback('native slot failed or timed out')
            if time.monotonic()>deadline:
                if slot=='gui-page' and applied and 'gui_model' in packet:self._failure(applied[0],TimeoutError('GUI reply missed its deadline'),severe=True)
                return fallback('aggregate slot budget exceeded')
            if time.monotonic()-self._last_summary>=1:
                self._last_summary=time.monotonic();self._queue()
            else:self._snapshot()
            return {'applied':bool(applied),'fallback':False,'value':current,'packages':applied}
        except (ValueError,TypeError,KeyError,OverflowError,RecursionError):return fallback('invalid slot request')
        finally:self.gate.release()

    def flush(self,timeout=3):
        # Control plane only, never a camera callback.
        if self.writer is None or not self.writer.is_alive():return True
        self._queue();stop=time.monotonic()+timeout
        while self.events.unfinished_tasks and time.monotonic()<stop:time.sleep(.01)
        return not self.events.unfinished_tasks

    def close(self):
        if self.closed:return
        self.closed=True
        if self.loader and self.loader.is_alive():self.loader.join(MAX_PACKAGES*self.startup_seconds+2)
        with self.gate:
            for executor in self.executors.values():executor.close()
            self.executors.clear()
            for package in self.gui.bindings:self.gui.remove(package)
            for record in self.records.values():record['loaded']=False
            if self.writer:self.flush();self.stop_writer.set();self.writer.join(2)
