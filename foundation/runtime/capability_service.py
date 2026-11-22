"""Foundation-owned native control plane. Only fixed lifecycle verbs, no shell."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import stat
import sys
import threading

sys.path.insert(0,str(Path(__file__).resolve().parent))
from capability_broker import SlotBroker
from capability_manifest import canonical, decode, REGISTRY
from capability_slots import SlotManager, directory, owned

CONTROL='run/a5-2x/sdk/control.sock'


def request(root,action,timeout=25):
    root=Path(root).resolve(strict=True);path=root/CONTROL
    if path.resolve()!=path:raise ValueError('indirect native control socket')
    for parent in (path.parent,*path.parent.parents):
        if not parent.is_relative_to(root):break
        info=parent.stat()
        if info.st_uid!=os.geteuid() or info.st_mode&0o022:raise ValueError('unowned native control directory')
    info=path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('unowned native control socket')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout);conn.connect(str(path));conn.sendall(canonical({'action':action}));data=b''
        while not data.endswith(b'\n'):
            chunk=conn.recv(4096)
            if not chunk or len(data)+len(chunk)>128*1024:raise RuntimeError('invalid native control response')
            data+=chunk
        result=decode(data)
        if not result.get('ok'):raise RuntimeError(result.get('error','native lifecycle failed'))
        return result['result']


def require_runtime(status,entries,previous=None,target=None):
    """Reject newly degraded survivors; preserve already fused stock fallbacks."""
    previous=(previous or {}).get('packages',{})
    failures=[]
    for package,entry in entries.items():
        current=status.get('packages',{}).get(package,{})
        old=previous.get(package,{})
        known_fuse=(package!=target and old.get('fused') is True and
                    old.get('archive_sha256')==entry['archive_sha256'])
        matching=current.get('archive_sha256')==entry['archive_sha256']
        if not matching or not (current.get('loaded') or (known_fuse and current.get('fused'))):failures.append(package)
    if not status.get('running') or status.get('global_error') or failures:
        raise RuntimeError('native runtime activation rejected; unhealthy packages: '+', '.join(failures))
    return status


class NativeService:
    def __init__(self,root,trust,crypto=None):
        self.root=Path(root).resolve(strict=True);self.trust=Path(trust);self.crypto=crypto
        self.manager=None;self.broker=None;self.ledger_sha=None;self.stopped=threading.Event()

    def quiesce(self):
        if self.broker:self.broker.close();self.broker=None
        if self.manager:self.manager.close();self.manager=None
        self.ledger_sha=None
        return {'quiesced':True}

    def activate(self):
        self.quiesce()
        pending=self.root/'data/local/a5-2x/native-journal/pending'
        if pending.exists():
            phase=decode(owned(self.root,pending/'state.json',256*1024,0o600)).get('phase')
            if phase not in ('applied','committed','rolled-back'):raise RuntimeError('native transaction has not reached an activation boundary')
        raw=owned(self.root,self.root/REGISTRY,256*1024,0o600) if os.path.lexists(self.root/REGISTRY) else b''
        snapshot=hashlib.sha256(raw).hexdigest()
        self.manager=SlotManager(self.root,trusted_keys=sorted(self.trust.glob('*.pem')),crypto_library=self.crypto)
        self.manager.start(background=False);status=self.manager.wait_ready()
        if not status['enabled'] or status.get('global_error'):
            self.quiesce();raise RuntimeError('native runtime activation rejected: '+json.dumps(status,ensure_ascii=False))
        after=owned(self.root,self.root/REGISTRY,256*1024,0o600) if os.path.lexists(self.root/REGISTRY) else b''
        if hashlib.sha256(after).hexdigest()!=snapshot:self.quiesce();raise RuntimeError('native ledger changed during activation')
        self.ledger_sha=snapshot
        self.broker=SlotBroker(self.manager)
        if not self.broker.start():self.quiesce();raise RuntimeError('native broker did not start')
        return self.status()

    def status(self):
        return {'running':self.manager is not None,'pid':os.getpid(),'ledger_sha256':self.ledger_sha,
                **(self.manager.refresh_status() if self.manager else {'enabled':False,'packages':{}})}

    def action(self,verb):
        if verb=='quiesce':return self.quiesce()
        if verb=='activate':return self.activate()
        if verb=='status':return self.status()
        if verb=='shutdown':self.stopped.set();return self.quiesce()
        raise ValueError('unknown native lifecycle verb')

    def run(self,owner=None):
        path=self.root/CONTROL;directory(self.root,path.parent)
        if len(os.fsencode(path))>100:raise ValueError('native control path exceeds bound')
        lock=path.with_suffix('.lock')
        if os.path.lexists(lock):owned(self.root,lock,4096,0o600)
        fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        bound=None
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if os.path.lexists(path):
                info=path.lstat();record=decode(owned(self.root,lock,4096,0o600))
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600 or record!={'schema':1,'device':info.st_dev,'inode':info.st_ino}:
                    raise ValueError('foreign native control endpoint')
                path.unlink()
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
                server.bind(str(path));path.chmod(0o600);bound=path.stat()
                os.ftruncate(fd,0);os.lseek(fd,0,0);os.write(fd,canonical({'schema':1,'device':bound.st_dev,'inode':bound.st_ino}));os.fsync(fd)
                server.listen(4);server.settimeout(.2)
                # A boot with pending files never executes partially applied code.
                if not (self.root/'data/local/a5-2x/native-journal/pending').exists():
                    try:self.activate()
                    except Exception:pass  # Keep control plane reachable for recovery.
                while not self.stopped.is_set():
                    if not self.root.exists():break
                    if owner:
                        try:os.kill(owner,0)
                        except ProcessLookupError:break
                    try:conn,_=server.accept()
                    except socket.timeout:continue
                    with conn:
                        if hasattr(socket,'SO_PEERCRED'):
                            import struct
                            _,uid,_=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                            if uid!=os.geteuid():continue
                        conn.settimeout(2);data=b''
                        try:
                            while not data.endswith(b'\n'):
                                chunk=conn.recv(1024)
                                if not chunk or len(data)+len(chunk)>1024:raise ValueError('invalid native control request')
                                data+=chunk
                            packet=decode(data)
                            if set(packet)!={'action'}:raise ValueError('invalid native control fields')
                            result={'ok':True,'result':self.action(packet['action'])}
                        except Exception as error:result={'ok':False,'error':str(error)[:10000]}
                        try:conn.sendall(canonical(result))
                        except OSError:pass
        finally:
            self.quiesce()
            if bound is not None and os.path.lexists(path):
                current=path.lstat()
                if (current.st_ino,current.st_dev)==(bound.st_ino,bound.st_dev):path.unlink()
            os.close(fd)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=Path('/'))
    parser.add_argument('--trust-dir',type=Path,required=True);parser.add_argument('--crypto-library');parser.add_argument('--owner',type=int)
    args=parser.parse_args();service=NativeService(args.root,args.trust_dir,args.crypto_library)
    signal.signal(signal.SIGTERM,lambda *_:service.stopped.set());signal.signal(signal.SIGINT,lambda *_:service.stopped.set())
    service.run(args.owner)

if __name__=='__main__':main()
