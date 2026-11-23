"""Foundation-owned local transport. No vendor hooks and no public network API."""
import array
import fcntl
import json
import mmap
import os
from pathlib import Path
import socket
import stat
import struct
import tempfile
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import threading

from capability_manifest import canonical, decode
from capability_slots import MAX_BYTES, SlotManager, directory, owned

MESSAGE=struct.Struct('<11I')
REPLY=struct.Struct('<i6I')
NAMES={1:'jpeg-return',2:'preview-frame',8:'device-command',16:'photo-geometry',4:'gui-page'}


def exact(conn,size):
    data=b''
    while len(data)<size:
        block=conn.recv(size-len(data))
        if not block:return None
        data+=block
    return data


class SlotBroker:
    def __init__(self,manager,*,path=None,allowed_bits=None):
        self.manager=manager;self.root=manager.root;self.socket=None;self.lockfd=None
        self.path=Path(path) if path is not None else self.root/'run/a5-2x/sdk/native.sock'
        if not self.path.is_relative_to(self.root/'run/a5-2x/sdk'):raise ValueError('broker path outside Foundation runtime')
        self.allowed_bits=frozenset(allowed_bits) if allowed_bits is not None else frozenset(NAMES)
        self.bound=None;self.stop=threading.Event();self.clients=set();self.handlers=set();self.guard=threading.Lock();self.thread=None

    def start(self):
        try:return self._start()
        except BaseException:
            self.close();raise

    def _start(self):
        # 0.4.x must not acquire a socket, create state, or load any plugin.
        _,enabled=self.manager._state()
        if not enabled:return False
        if len(os.fsencode(self.path))>100:raise ValueError('native socket path exceeds platform bound')
        directory(self.root,self.path.parent)
        lock=self.path.with_suffix('.lock')
        if os.path.lexists(lock):owned(self.root,lock,4096,0o600)
        self.lockfd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:fcntl.flock(self.lockfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BaseException:os.close(self.lockfd);self.lockfd=None;raise
        if os.path.lexists(self.path):
            info=self.path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600:
                raise ValueError('foreign native socket path')
            metadata=decode(owned(self.root,lock,4096,0o600))
            if metadata!={'schema':1,'device':info.st_dev,'inode':info.st_ino}:
                raise ValueError('native socket does not match its former owner record')
            self.path.unlink()
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.socket.bind(str(self.path));self.path.chmod(0o600);self.bound=self.path.stat()
        os.ftruncate(self.lockfd,0);os.lseek(self.lockfd,0,0)
        os.write(self.lockfd,canonical({'schema':1,'device':self.bound.st_dev,'inode':self.bound.st_ino}));os.fsync(self.lockfd)
        self.socket.listen(4);self.socket.settimeout(.2)
        self.thread=threading.Thread(target=self._accept,daemon=True);self.thread.start();return True

    def _accept(self):
        while not self.stop.is_set():
            try:conn,_=self.socket.accept()
            except socket.timeout:continue
            except OSError:break
            if hasattr(socket,'SO_PEERCRED'):
                pid,uid,gid=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                if uid!=os.geteuid():conn.close();continue
            with self.guard:
                if len(self.clients)>=4:conn.close();continue
                self.clients.add(conn)
            handler=threading.Thread(target=self._client,args=(conn,),daemon=True)
            with self.guard:self.handlers.add(handler)
            handler.start()

    def _client(self,conn):
        files=[];maps=[]
        try:
            # The broker creates the regions; a client cannot inject arbitrary fds.
            folder=self.root/'run/a5-2x/sdk/native';directory(self.root,folder)
            for name in ('client-in-','client-out-'):
                fd,path=tempfile.mkstemp(prefix=name,dir=folder);os.ftruncate(fd,MAX_BYTES)
                files.append(fd);maps.append(mmap.mmap(fd,MAX_BYTES,access=mmap.ACCESS_WRITE))
                if name=='client-out-':
                    ro=os.open(path,os.O_RDONLY|os.O_NOFOLLOW);files.append(ro)
                os.unlink(path)
            conn.settimeout(None)
            conn.sendmsg([b'S'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[files[0],files[2]]))])
            while not self.stop.is_set():
                raw=exact(conn,MESSAGE.size)
                if raw is None:return
                magic,abi,bit,w,h,fmt,mode,size,capacity,names,meta=MESSAGE.unpack(raw)
                if magic!=0x41355332 or abi!=1 or bit not in NAMES or bit not in self.allowed_bits or size+names+meta>MAX_BYTES or capacity>MAX_BYTES or names>64 or meta>16384:
                    return
                source=maps[0][:size];name=maps[0][size:size+names].decode('utf-8','strict')
                metadata=maps[0][size+names:size+names+meta].decode('utf-8','strict')
                slot=NAMES[bit]
                if bit in (1,2):request={'data':source,'width':w,'height':h,'capacity':capacity}
                elif bit==4:
                    request={'package_id':name}
                    if mode in (1,2):
                        request['gui_model']=decode(metadata)
                        if not isinstance(request['gui_model'],dict) or request['gui_model'].get('kind')!=('init' if mode==1 else 'event'):return
                    elif mode!=0:return
                elif bit==16:request={'width':w,'height':h,'mode':mode}
                else:
                    value=decode(metadata)
                    if mode==1:
                        if set(value)!={'package_id','input'}:return
                        request={'name':name,'input':value['input'],'package_id':value['package_id']}
                    elif mode==0:request={'name':name,'input':value}
                    else:return
                if bit==1:request['metadata']=metadata or None
                if bit==2:request['pixel_format']=fmt
                result=self.manager.dispatch(slot,request)
                code=0 if result['applied'] or (bit in (1,2) and not result['fallback']) else -4
                if code!=0 and result.get('reason') in ('aggregate slot budget exhausted','aggregate slot budget exceeded'):code=-5
                if code!=0 and result.get('reason')=='native dispatch busy':code=-2
                rectangle=(0,0,0,0,0);output=b''
                if result['applied']:
                    if bit in (1,2):output=result['value']
                    elif bit==8 or (bit==4 and mode in (1,2)):output=canonical(result['value']).rstrip(b'\n')
                    elif bit==16:
                        value=result['value'];rectangle=tuple(value[k] for k in ('abi','x','y','width','height'))
                    if len(output)>capacity:code=-3;output=b''
                if output:maps[1][:len(output)]=output
                conn.sendall(REPLY.pack(code,len(output),*rectangle))
        except (OSError,ValueError,KeyError,TypeError,struct.error):pass
        finally:
            conn.close()
            for region in maps:region.close()
            for fd in files:os.close(fd)
            with self.guard:
                self.clients.discard(conn);self.handlers.discard(threading.current_thread())

    def close(self):
        self.stop.set()
        if self.socket:self.socket.close()
        with self.guard:
            for conn in self.clients:
                try:conn.shutdown(socket.SHUT_RDWR)
                except OSError:pass
        if self.thread:self.thread.join(1)
        with self.guard:handlers=tuple(self.handlers)
        for handler in handlers:handler.join(6)
        if self.lockfd is not None:
            if self.bound is not None and os.path.lexists(self.path):
                current=self.path.lstat()
                if (current.st_dev,current.st_ino)==(self.bound.st_dev,self.bound.st_ino):self.path.unlink()
            os.close(self.lockfd);self.lockfd=None


def main():
    import argparse,signal
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('/'))
    parser.add_argument('--trust-dir',type=Path,required=True)
    parser.add_argument('--crypto-library')
    args=parser.parse_args()
    root=args.root.resolve(strict=True)
    keys=sorted(args.trust_dir.glob('*.pem'))
    manager=SlotManager(root,trusted_keys=keys,crypto_library=args.crypto_library)
    broker=SlotBroker(manager)
    try:
        if not broker.start():return
        manager.start(background=True)
        signal.signal(signal.SIGTERM,lambda *_:broker.stop.set())
        signal.signal(signal.SIGINT,lambda *_:broker.stop.set())
        while not broker.stop.wait(.2):pass
    finally:broker.close();manager.close()


if __name__=='__main__':main()
