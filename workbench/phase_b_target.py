"""Fixed, target-side Phase B preview controller.  It intentionally has no CLI.

The staged copy is invoked by the host only after it has verified candidate
evidence.  This module repeats all target-relevant checks before importing the
Foundation runtime and never provides a generic command execution path.
"""
import hashlib
import fcntl
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import sys
import threading
import time

VERSION = "1.1.0-target.6"
SUPPORTED_VERSIONS=frozenset(("1.1.0-target.5","1.1.0-target.6"))
STAGE_PREFIX = "phase-b-controller-"
MAX_JSON = 64 * 1024
MAX_MARKER = 16 * 1024 * 1024
FIXED = ("target.py", "release.json", "release.json.sig", "phase-b-preview.json",
         "phase-b-preview.json.sig", "build.json", "build.json.sig",
         "sdk-example-preview-marker-0.1.0.tar.gz",
         "sdk-example-preview-marker-0.1.0.tar.gz.sig", "operator.json", "request.json")

# This is deliberately stdlib-only because the host executes it before staging.
PROBE_SOURCE = r'''import hashlib,json,os,re,stat,time
from pathlib import Path
def _pb_read(root, name, limit=65536, pseudo=False):
 p=root/name
 try:
  if p.resolve(strict=True)!=p or not p.is_relative_to(root): raise ValueError('indirect path')
  for q in (p,*p.parents):
   if not q.is_relative_to(root): break
   qs=q.lstat()
   if qs.st_uid!=os.geteuid() or qs.st_mode&0o022: raise ValueError('unsafe owner')
   if q==root: break
  s=p.stat()
  if not stat.S_ISREG(s.st_mode) or s.st_size>limit: raise ValueError('invalid file')
  fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
  try:
   actual=os.fstat(fd)
   if (actual.st_dev,actual.st_ino)!=(s.st_dev,s.st_ino): raise ValueError('replaced file')
   with os.fdopen(fd,'rb',closefd=False) as f: raw=f.read(limit+1)
  finally: os.close(fd)
  if len(raw)>limit or (not pseudo and (s.st_nlink!=1 or len(raw)!=s.st_size)): raise ValueError('changed or oversized file')
  return raw
 except FileNotFoundError: return None
def _pb_json(root,name,limit=65536):
 raw=_pb_read(root,name,limit)
 return None if raw is None else _pb_decode(raw)
def _pb_decode(raw):
 def pairs(rows):
  result={}
  for k,v in rows:
   if k in result: raise ValueError('duplicate probe field')
   result[k]=v
  return result
 return json.loads(raw,object_pairs_hook=pairs)
def _pb_stat(root,name):
 try:
  s=os.statvfs(root/name); return s.f_blocks*s.f_frsize,s.f_bavail*s.f_frsize,s.f_files,s.f_favail
 except OSError: return None,None,None,None
def inspect_device(root='/',fixture=False):
 root=Path(root).resolve(strict=True)
 fixture_doc=_pb_json(root,'.phase-b-device.json',4096) if fixture else None
 if fixture:
  if not isinstance(fixture_doc,dict) or fixture_doc.get('fixture') is not True: raise ValueError('explicit Phase B fixture marker required')
  camera,boot,architecture=(fixture_doc.get(k) for k in ('camera_id','boot','architecture'))
 else:
  if root!=Path('/') or os.geteuid()!=0: raise ValueError('real Phase B probe requires Linux Root /')
  found=[]
  for p in Path('/sys/kernel/config/usb_gadget').glob('*/strings/*/product'):
   try:
    gadget=p.parents[2]
    if not (_pb_read(Path('/'),str(gadget/'UDC').lstrip('/'),4096,True) or b'').strip(): continue
    raw=_pb_read(Path('/'),str(p).lstrip('/'),4096,True); m=re.fullmatch(rb'OsmoAction5pro_SN:([0-9A-F]{8})\n?',raw or b'')
    if m: found.append(m.group(1).decode())
   except (OSError,ValueError): pass
  if len(set(found))!=1: raise ValueError('unavailable or ambiguous bound USB gadget camera identity')
  camera=found[0]; boot=(_pb_read(root,'proc/sys/kernel/random/boot_id',4096,True) or b'').decode().strip(); architecture=os.uname().machine
 if not isinstance(camera,str) or not re.fullmatch('[A-F0-9]{8}',camera) or not isinstance(boot,str) or not boot or not isinstance(architecture,str) or not architecture: raise ValueError('invalid device identity')
 active=_pb_json(root,'data/local/a5-2x/active-packages.json',262144) or {}; packages=active.get('packages',{}) if isinstance(active,dict) else {}
 if active.get('profile')!='ac204-b4deabe-5.15.123-ab602' or type(active.get('protocol')) is not int or active['protocol']!=2 or not isinstance(packages,dict): raise ValueError('installed ledger profile differs')
 installed={k:v.get('version') for k,v in packages.items() if isinstance(v,dict)}
 registered_paths=set()
 for package, record in packages.items():
  files=record.get('files') if isinstance(record,dict) else None
  if not isinstance(files,list) or not files: raise ValueError('installed manifest missing files')
  for row in files:
   if not isinstance(row,dict) or not {'path','sha256','mode'} <= set(row) or not isinstance(row['path'],str) or row['path'].startswith('/') or not re.fullmatch('[a-f0-9]{64}',row['sha256']) or type(row['mode']) is not int: raise ValueError('installed manifest invalid')
   name=Path(row['path'])
   if '..' in name.parts or not (name.is_relative_to('data/local/a5-2x') or name.is_relative_to('usr/lib/systemd/system')) or row['path'] in registered_paths: raise ValueError('installed ownership scope differs')
   registered_paths.add(row['path'])
   actual=_pb_read(root,row['path'],8*1024*1024)
   if actual is None or hashlib.sha256(actual).hexdigest()!=row['sha256'] or stat.S_IMODE((root/row['path']).stat().st_mode)!=row['mode']: raise ValueError('installed bytes differ')
 health=_pb_json(root,'run/a5-2x/foundation-status.json') or {}; ready=bool(health.get('ready') is True and health.get('packages')==installed and health.get('protocol')==active.get('protocol')==2)
 prod=_pb_read(root,'data/local/a5-2x/foundation/native-adapters.json',4096); prod_hash=hashlib.sha256(prod).hexdigest() if prod is not None else None
 if prod is not None and (type(_pb_decode(prod).get('schema')) is not int or _pb_decode(prod).get('enabled') is not False or _pb_decode(prod)!={'schema':1,'profile':'ac204-b4deabe-5.15.123-ab602','enabled':False,'policy':'offline-only'}): raise ValueError('production adapter policy is not exact OFF')
 registry=_pb_read(root,'data/local/a5-2x/native-capabilities.json',262144); native_hash=hashlib.sha256(registry).hexdigest() if registry is not None else None
 native_registered=False
 if registry is not None:
  doc=_pb_decode(registry)
  if not isinstance(doc,dict) or type(doc.get('schema')) is not int or doc.get('schema')!=1 or doc.get('profile')!=active['profile'] or not isinstance(doc.get('packages'),dict): raise ValueError('native ledger malformed')
  native_registered=bool(doc['packages'])
 pending=any((root/p).exists() or (root/p).is_symlink() for p in ('data/local/a5-workbench-protocol2/journal/pending','data/local/a5-2x/native-journal/pending','data/local/a5-2x/sdk-journal/pending'))
 preview=any(os.path.lexists(root/'run/a5-2x/sdk'/n) for n in ('preview-session.enabled','preview-session.sock','adapters.enabled'))
 worker=False
 if not fixture:
  for p in Path('/proc').glob('[0-9]*/cmdline'):
   try:
    if p.stat().st_uid!=0: continue
    raw=_pb_read(Path('/'),str(p).lstrip('/'),65536,True)
    if raw: worker=worker or any(arg.rsplit(b'/',1)[-1]==b'capability_worker.py' for arg in raw.split(b'\0'))
   except FileNotFoundError: continue
   except (OSError,ValueError): worker=True
 worker=worker or any(os.path.lexists(root/'run/a5-2x/sdk'/n) for n in ('control.sock','native.sock'))
 dt,df,di,dfi=_pb_stat(root,'data'); rt,rf,ri,rfi=_pb_stat(root,'run')
 return {'device_unix_time':time.time(),'device_monotonic':time.monotonic(),'camera_id':camera,'boot':boot,'profile':active.get('profile'),'architecture':architecture,'installed':installed,'ready':ready,'pending':pending,'production_policy_sha256':prod_hash,'native_ledger_sha256':native_hash,'native_registered':native_registered,'native_service_present':worker,'preview_present':preview,'data_total_bytes':dt,'data_free_bytes':df,'data_free_inodes':dfi,'run_total_bytes':rt,'run_free_bytes':rf,'run_free_inodes':rfi}
'''

def _emit(out, doc):
    out.write(json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n")
    out.flush()

def _decode(raw):
    def pairs(rows):
        result = {}
        for key, value in rows:
            if key in result: raise ValueError("duplicate JSON field")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)

def _safe_file(stage, name, limit=MAX_JSON):
    path = stage / name
    if path.is_symlink(): raise ValueError("staging symlink")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("unsafe staged file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        actual = os.fstat(fd)
        if (actual.st_dev, actual.st_ino, actual.st_size) != (info.st_dev, info.st_ino, info.st_size): raise ValueError("staged file changed")
        data = os.read(fd, limit + 1)
    finally: os.close(fd)
    if len(data) != info.st_size: raise ValueError("staged file changed")
    return data

def _probe(root, fixture):
    scope = {"__builtins__": __builtins__}
    exec(PROBE_SOURCE, scope)
    return scope["inspect_device"](str(root), fixture)

def _validate_stage(stage, root, fixture):
    supplied = Path(stage)
    if supplied.is_symlink() or supplied.resolve(strict=True) != supplied.absolute(): raise ValueError("indirect stage")
    stage = supplied.resolve(strict=True)
    if stage.parent != root / "run/a5-2x" or not re.fullmatch(STAGE_PREFIX + r"[a-f0-9]{32}", stage.name): raise ValueError("invalid fixed stage")
    info = stage.stat()
    for parent in (stage, *stage.parents):
        if not parent.is_relative_to(root): break
        meta = parent.lstat()
        if parent.is_symlink() or meta.st_uid != os.geteuid() or meta.st_mode & 0o022: raise ValueError("unsafe stage parent")
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid(): raise ValueError("unsafe stage")
    if set(p.name for p in stage.iterdir()) != set(FIXED): raise ValueError("unexpected staged path")
    values = {name: _safe_file(stage, name, MAX_MARKER if name.endswith(".tar.gz") else MAX_JSON) for name in FIXED}
    request = _decode(values["request.json"])
    if set(request) != {"schema", "duration", "operator", "files"} or type(request["schema"]) is not int or request["schema"] != 1 or type(request["duration"]) is not int or not 10 <= request["duration"] <= 300 or not isinstance(request["operator"], dict): raise ValueError("invalid request")
    # request.json is deliberately absent: including its digest would make a
    # self-referential request hash.  operator.json is bound by both its digest
    # and request.operator equality.
    expected = set(FIXED) - {"request.json"}
    if set(request["files"]) != expected: raise ValueError("invalid request file list")
    for name, item in request["files"].items():
        if set(item) != {"sha256", "bytes"} or type(item["bytes"]) is not int or item["bytes"] != len(values[name]) or item["sha256"] != hashlib.sha256(values[name]).hexdigest(): raise ValueError("staged file digest differs")
        if name.endswith(".sig") and len(values[name]) != 64: raise ValueError("invalid signature size")
    operator = _decode(values["operator.json"])
    if request["operator"] != operator: raise ValueError("operator differs from request")
    if type(operator.get("issued_at")) is not int or type(operator.get("expires_at")) is not int or request["duration"] != operator["expires_at"] - operator["issued_at"]: raise ValueError("request duration differs")
    nonce = stage.name[-32:]
    if operator.get("nonce") != nonce: raise ValueError("stage nonce differs")
    return values, request, operator

def _remove_stage_owned(stage, values):
    """Only delete the exact files we read; retain any changed/unknown evidence."""
    stage = Path(stage)
    if set(p.name for p in stage.iterdir()) != set(FIXED): raise ValueError("stage changed before cleanup")
    for name, expected in values.items():
        path = stage / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(expected).digest():
            raise ValueError("stage changed before cleanup")
    for name in FIXED: (stage / name).unlink()
    stage.rmdir()

def _production_is_off(root):
    raw = _safe_runtime(root, "data/local/a5-2x/foundation/native-adapters.json", 4096)
    doc=_decode(raw)
    return type(doc.get("schema")) is int and doc.get("enabled") is False and doc == {"schema": 1, "profile": "ac204-b4deabe-5.15.123-ab602", "enabled": False, "policy": "offline-only"}

def _safe_runtime(root, relative, limit):
    path = root / relative
    if path.is_symlink(): raise ValueError("runtime symlink")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_size > limit: raise ValueError("unsafe runtime file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        actual = os.fstat(fd); raw = os.read(fd, limit + 1)
    finally: os.close(fd)
    if (actual.st_dev, actual.st_ino, actual.st_size) != (info.st_dev, info.st_ino, info.st_size) or len(raw) != info.st_size: raise ValueError("runtime changed")
    return raw

def _maintenance_lock(root):
    journal=root/('.transactions' if root!=Path('/') else 'data/local/a5-workbench-protocol2/journal')
    for parent in (journal,*journal.parents):
        if not parent.is_relative_to(root):break
        meta=parent.lstat()
        if parent.resolve()!=parent or not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=os.geteuid() or meta.st_mode&0o022:
            raise ValueError('unsafe package maintenance journal')
    file=journal/'.lifecycle.lock'
    if os.path.lexists(file):
        meta=file.lstat()
        if file.resolve()!=file or not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or meta.st_uid!=os.geteuid() or stat.S_IMODE(meta.st_mode)!=0o600:
            raise ValueError('unsafe package maintenance lock')
    fd=os.open(file,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        info=os.fstat(fd);actual=file.lstat()
        if (info.st_dev,info.st_ino)!=(actual.st_dev,actual.st_ino) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:
            raise ValueError('package lock changed')
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('another package maintenance transaction is active')
        return fd
    except BaseException:os.close(fd);raise


def _runtime_import(root):
    trusted = root / "data/local/a5-2x/foundation"
    # Same verified parent/ownership rules as the read-only probe, before import.
    scope = {}; exec(PROBE_SOURCE, scope)
    active = scope['_pb_json'](root, 'data/local/a5-2x/active-packages.json', 262144)
    rows = {row['path']:row for row in active['packages']['foundation']['files']}
    for parent in (trusted, *trusted.parents):
        if not parent.is_relative_to(root): break
        info=parent.lstat()
        if parent.resolve()!=parent or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022:
            raise ValueError('unsafe installed runtime parent')
    for file in trusted.glob('*.py'):
        name=str(file.relative_to(root)); row=rows.get(name)
        if row is None or row.get('mode')!=0o644 or hashlib.sha256(scope['_pb_read'](root,name,8*1024*1024)).hexdigest()!=row.get('sha256'):
            raise ValueError('unregistered or changed Foundation module')
    if not all(str(trusted.relative_to(root)/name) in rows for name in ('preview_session.py','capability_slots.py','capability_worker.py','capability_crypto.py')):
        raise ValueError('required installed Foundation module missing')
    # -B disables writes; a fresh private cache prefix also prevents stale pyc reads.
    import tempfile
    cache=Path(tempfile.mkdtemp(prefix='phase-b-bytecode-',dir=root/'run/a5-2x'))
    sys.pycache_prefix=str(cache); sys.dont_write_bytecode=True
    cache.rmdir()
    sys.path.insert(0,str(trusted))
    from preview_session import approve, PreviewTestSession
    return approve,PreviewTestSession

def _close_session(session, root):
    try:return _close_session_impl(session,root)
    except BaseException:return False  # Never escape outer stage/receipt finally.


def _close_session_impl(session, root):
    """Always attempt each owned resource, even when old runtime close fails."""
    # The original Foundation timer may already be inside close(). Join it
    # before reading mutable executor/scratch collections. No lease is extended.
    timer=getattr(session,'timer',None)
    if timer:
        timer.cancel()
        if hasattr(timer,'join') and timer is not threading.current_thread():
            if getattr(timer,'ident',0) is not None:timer.join(timeout=55)
            if timer.is_alive():return False
    manager=getattr(session,'manager',None); broker=getattr(session,'broker',None)
    executors=tuple(getattr(manager,'executors',{}).values()) if manager else ()
    hint_inode=getattr(session,'hint_inode',None)
    original_fd=getattr(session,'lock_fd',None)
    fd_identity=None
    if original_fd is not None:
        try:
            item=os.fstat(original_fd);fd_identity=(item.st_dev,item.st_ino)
        except OSError:pass
    scratch=[]
    for executor in executors:
        folder=getattr(executor,'folder',None)
        if folder is not None and folder.exists():
            meta=folder.lstat()
            scratch.append((executor,folder,(meta.st_dev,meta.st_ino),{f.name:(f.lstat().st_dev,f.lstat().st_ino) for f in folder.iterdir()}))
    failed=False
    try: session.close()
    except BaseException: failed=True
    def attempt(fn):
        nonlocal failed
        try:fn()
        except BaseException:failed=True
    timer=getattr(session,'timer',None)
    if timer:attempt(timer.cancel)
    if broker:
        attempt(broker.close)
        sock=getattr(broker,'socket',None)
        if sock:attempt(sock.close)
        def remove_socket():
            path=getattr(broker,'path',None);bound=getattr(broker,'bound',None)
            if path is not None and os.path.lexists(path):
                current=Path(path).lstat()
                if bound is None or (current.st_dev,current.st_ino)!=(bound.st_dev,bound.st_ino):raise ValueError('preview socket replaced')
                Path(path).unlink()
        attempt(remove_socket)
    def clear_hint():
        hint=root/'run/a5-2x/sdk/preview-session.enabled'
        if hint_inode and os.path.lexists(hint):
            item=hint.lstat()
            if item.st_ino!=hint_inode or not stat.S_ISREG(item.st_mode):raise ValueError('preview hint replaced')
            hint.unlink()
    attempt(clear_hint)
    for executor in executors:
        process=getattr(executor,'process',None)
        if process is not None and process.poll() is None:
            attempt(executor.abort)
            attempt(lambda p=process:p.wait(timeout=2))
    for executor,folder,identity,entries in scratch:
        def clear_scratch(executor=executor,folder=folder,identity=identity,entries=entries):
            if not os.path.lexists(folder):return
            process=getattr(executor,'process',None)
            if process is not None and process.poll() is None:raise ValueError('worker still alive')
            meta=folder.lstat()
            if (meta.st_dev,meta.st_ino)!=identity or folder.resolve()!=folder or not folder.is_relative_to(root/'run/a5-2x/sdk/native'):
                raise ValueError('worker scratch replaced')
            for file in folder.iterdir():
                info=file.lstat()
                if (info.st_dev,info.st_ino)!=entries.get(file.name) or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid():
                    raise ValueError('worker scratch changed')
            for file in folder.iterdir():file.unlink()
            folder.rmdir()
        attempt(clear_scratch)
    if manager:
        stopper=getattr(manager,'stop_writer',None)
        if stopper:attempt(stopper.set)
        writer=getattr(manager,'writer',None)
        if writer:attempt(lambda:writer.join(timeout=2))
    # Normal close sets lock_fd None. Never close a reused integer descriptor.
    if original_fd is not None and getattr(session,'lock_fd',None)==original_fd:
        def release_lock():
            actual=os.fstat(original_fd)
            if (actual.st_dev,actual.st_ino)!=fd_identity:raise ValueError('lifecycle lock replaced')
            os.close(original_fd);session.lock_fd=None
        attempt(release_lock)
    return not failed

class CommandReader:
    def __init__(self,source):self.source=source;self.buffer=bytearray();self.eof=False
    def read(self,seconds):
        if b'\n' not in self.buffer and not self.eof:
            try:fd=self.source.fileno()
            except (AttributeError,OSError):
                raw=self.source.readline(65)
                if raw not in ('status\n','stop\n',''):raise ValueError('invalid stdin command')
                return raw
            if not select.select([fd],[],[],seconds)[0]:return None
            raw=os.read(fd,65)
            if not raw:self.eof=True
            self.buffer.extend(raw)
        if b'\n' in self.buffer:
            raw,_,rest=self.buffer.partition(b'\n');self.buffer[:]=rest
            if raw not in (b'status',b'stop'):raise ValueError('invalid stdin command')
            return raw.decode()+'\n'
        if len(self.buffer)>64:raise ValueError('stdin command exceeds bound')
        if self.buffer and not any(line.startswith(self.buffer) for line in (b'status\n',b'stop\n')):raise ValueError('invalid stdin command prefix')
        if self.eof:
            if self.buffer:raise ValueError('incomplete stdin command')
            return ''
        return None

def serve(stage, stdin, stdout, *, root=Path("/"), fixture=False, crypto_library=None,
          session_factory=None, clock=time.time, monotonic=time.monotonic, poll_seconds=1):
    root = Path(root).resolve(strict=True)
    if fixture:
        if root == Path("/"): raise ValueError("fixture must not use /")
    elif root != Path("/") or os.geteuid() != 0: raise ValueError("target requires Root /")
    session = None; session_id = None; reason = "failed"; clean = False; failed = False
    values=None; probe=None; reader=CommandReader(stdin);held_lock=None
    previous_term = None
    if threading.current_thread() is threading.main_thread():
        previous_term = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(RuntimeError("SIGTERM")))
    try:
        values, request, operator = _validate_stage(stage, root, fixture)
        held_lock=_maintenance_lock(root)
        probe = _probe(root, fixture)
        cohort = {"foundation": "0.5.3", "a5CLI": "0.5.2", "photo-enhance": "0.5.2", "devtools-ui": "0.5.2"}
        if probe["boot"] != operator.get("boot") or probe["camera_id"] != operator.get("camera_id") or probe["installed"] != cohort or not probe["ready"] or probe["pending"] or probe["native_registered"] or probe["preview_present"] or probe["native_service_present"] or probe.get("architecture")!="aarch64" or not _production_is_off(root): raise ValueError("target preflight differs")
        # Existing stage is already charged to /run; reserve runtime maps/logs too.
        for prefix,extra in (('data',2*1024*1024),('run',(160+2)*1024*1024)):
            available=probe.get(prefix+'_free_bytes');inodes=probe.get(prefix+'_free_inodes')
            if type(available) is not int or type(inodes) is not int or available<16*1024*1024+extra or inodes<128:
                raise ValueError('target '+prefix+' capacity insufficient')
        release, policy, build = (_decode(values[name]) for name in ("release.json", "phase-b-preview.json", "build.json"))
        version=release.get("version")
        if not isinstance(version,str) or version not in SUPPORTED_VERSIONS or release.get("workbench") != version or policy.get("version") != version or build.get("target_test_policy", {}).get("version") != version or build.get("phase_b_policy", {}).get("version") != version: raise ValueError("matching signed target.5/target.6 evidence required")
        if policy.get("cohort") != cohort or operator.get("policy_sha256") != hashlib.sha256(values["phase-b-preview.json"]).hexdigest(): raise ValueError("policy binding differs")
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", probe["boot"]): raise ValueError("unsafe boot identifier")
        used = root / "run/a5-2x/phase-b-used-nonces"; used.mkdir(mode=0o700, parents=True, exist_ok=True)
        meta = used.lstat()
        if used.is_symlink() or not stat.S_ISDIR(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o700 or meta.st_uid != os.geteuid() or len(list(used.iterdir())) > 1024: raise ValueError("unsafe nonce tombstones")
        tomb = used / (probe["boot"] + "-" + operator["nonce"])
        approve, Session = _runtime_import(root)
        approval = approve(root, values["release.json"], values["release.json.sig"], values["phase-b-preview.json"], values["phase-b-preview.json.sig"], values["build.json"], values["build.json.sig"], values["sdk-example-preview-marker-0.1.0.tar.gz"], values["sdk-example-preview-marker-0.1.0.tar.gz.sig"], operator, crypto_library=crypto_library)
        fd = os.open(tomb, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600); os.close(fd)
        session = (session_factory or Session)(root, approval, **({"crypto_library": crypto_library} if session_factory is None else {}))
        session.adopt_lock(held_lock);held_lock=None
        state = session.start(); session_id = operator["nonce"]
        monotonic_deadline=monotonic()+max(0,min(request["duration"],approval.expires_at-clock()))
        _emit(stdout, {"event":"START", "session":session_id, "expires_at":approval.expires_at, "policy_sha256":approval.policy_sha256, "boot":approval.boot, "marker_sha256":approval.archive_sha256, "status":"running"})
        while True:
            now = clock()
            if now >= approval.expires_at or monotonic()>=monotonic_deadline: reason = "expired"; break
            status = session.manager.refresh_status() if hasattr(session.manager, "refresh_status") else session.manager.status()
            if status.get("global_error") or status.get("packages", {}).get("sdk-example-preview-marker", {}).get("loaded") is not True: reason = "worker-unhealthy"; break
            _emit(stdout, {"event":"STATUS", "session":session_id, "expires_at":approval.expires_at, "status":"running"})
            line = reader.read(min(poll_seconds, max(0, approval.expires_at-now),max(0,monotonic_deadline-monotonic())))
            if line is None: continue
            if line == "": reason = "eof"; break
            if len(line) > 64 or line not in ("status\n", "stop\n"): raise ValueError("invalid stdin command")
            if line == "stop\n": reason = "stop"; break
    except BaseException as error:
        failed=True;reason=str(error)[:128] or type(error).__name__
    finally:
        if session is not None:
            if not _close_session(session,root):failed=True;reason='session-close-failed'
        if held_lock is not None:
            # A signal can land between adopt_lock() and clearing our local fd.
            # Never close a descriptor reused after Session already released it.
            try:
                actual=os.fstat(held_lock)
                journal=root/('.transactions' if root!=Path('/') else 'data/local/a5-workbench-protocol2/journal')
                expected=(journal/'.lifecycle.lock').lstat()
                if (actual.st_dev,actual.st_ino)!=(expected.st_dev,expected.st_ino):
                    failed=True;reason='maintenance-fd-ownership-uncertain'
                else:os.close(held_lock)
            except OSError:
                # EBADF means the adopted session has already closed this fd.
                import errno
                if sys.exc_info()[1].errno!=errno.EBADF:failed=True;reason='maintenance-unlock-failed'
        if values is not None:
            try:_remove_stage_owned(stage,values)
            except BaseException:failed=True;reason='stage-cleanup-unconfirmed'
        try:
            after=_probe(root,fixture)
            clean=(probe is not None and not after['preview_present'] and not after['native_service_present'] and
                   after['pending'] is False and _production_is_off(root) and
                   after['production_policy_sha256']==probe['production_policy_sha256'] and
                   after['native_ledger_sha256']==probe['native_ledger_sha256'] and
                   after['native_registered'] is False and not os.path.lexists(stage))
        except BaseException:clean=False
        if previous_term is not None:signal.signal(signal.SIGTERM,previous_term)
    if not clean and not failed:reason='cleanup-unconfirmed'
    status='closed' if clean and not failed and reason in ('stop','expired','eof') else 'failed'
    _emit(stdout,{'event':'END','session':session_id,'reason':reason,'status':status,'clean':clean})
    return {'reason':reason,'clean':clean,'session':session_id,'status':status}

def main():
    if len(sys.argv) != 1: raise SystemExit("Phase B target helper accepts no arguments")
    result = serve(Path(__file__).resolve().parent, sys.stdin, sys.stdout)
    if result["status"]!="closed": raise SystemExit(2)

if __name__ == "__main__": main()
