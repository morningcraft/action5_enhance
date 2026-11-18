"""Bounded SDK status IPC. A stuck Binder getter must not freeze the guardian."""
import ctypes as C
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time

class StatusClient:
    def __init__(self, *, timeout=2.0, command=None):
        self.timeout=timeout;self.last=None;self.sequence=0;self.buffer=b'';self.closed=False
        self.read_fd,write_fd=os.pipe()
        try:
            self.proc=subprocess.Popen(command or [sys.executable,'-c','from guard_status import status_worker;status_worker()'],
                cwd=str(Path(__file__).resolve().parent),stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                pass_fds=(write_fd,),env={**os.environ,'A5_GUARD_REPLY_FD':str(write_fd)})
        except BaseException:
            os.close(self.read_fd);raise
        finally:os.close(write_fd)
        os.set_blocking(self.read_fd,False)

    def update(self):
        if self.closed:raise RuntimeError('SDK status worker closed')
        self.sequence+=1
        try:os.write(self.proc.stdin.fileno(),('%d\n'%self.sequence).encode())
        except (BrokenPipeError,OSError) as error:
            self.close();raise RuntimeError('SDK status worker unavailable: '+str(error)) from error
        deadline=time.monotonic()+self.timeout
        while True:
            while b'\n' in self.buffer:
                line,self.buffer=self.buffer.split(b'\n',1)
                try:reply=json.loads(line)
                except (ValueError,UnicodeError) as error:
                    self.close();raise RuntimeError('SDK status invalid reply') from error
                if 'error' in reply:
                    self.close();raise RuntimeError('SDK status worker: '+str(reply['error']))
                if reply.get('sequence')!=self.sequence:
                    self.close();raise RuntimeError('SDK status response sequence mismatch')
                state=reply.get('state')
                if not isinstance(state,dict):
                    self.close();raise RuntimeError('SDK status missing state')
                self.last=state;return state
            left=deadline-time.monotonic()
            if left<=0:
                self.close();raise RuntimeError('SDK status request exceeded %.2fs'%self.timeout)
            ready,_,_=select.select([self.read_fd],[],[],left)
            if not ready:continue
            chunk=os.read(self.read_fd,4096)
            if not chunk:
                code=self.proc.poll();self.close();raise RuntimeError('SDK status worker exited: '+str(code))
            self.buffer+=chunk
            if len(self.buffer)>65536:
                self.close();raise RuntimeError('SDK status response too large')

    def close(self):
        if self.closed:return
        self.closed=True
        try:self.proc.stdin.close()
        except (OSError,BrokenPipeError):pass
        if self.proc.poll() is None:
            try:self.proc.terminate()
            except ProcessLookupError:pass
            try:self.proc.wait(timeout=.2)
            except subprocess.TimeoutExpired:
                try:self.proc.kill()
                except ProcessLookupError:pass
                self.proc.wait(timeout=.2)
        os.close(self.read_fd)


def status_worker():
    fd=int(os.environ.pop('A5_GUARD_REPLY_FD'))
    def emit(value):
        data=(json.dumps(value,separators=(',',':'))+'\n').encode()
        while data:
            n=os.write(fd,data);data=data[n:]
    try:
        # Linux standard process-death API: no orphan can retain a dead SDK
        # connection if its guardian is killed while a Binder call is stuck.
        if sys.platform.startswith('linux'):
            parent=os.getppid();lib=C.CDLL(None,use_errno=True)
            lib.prctl.argtypes=[C.c_int,C.c_ulong,C.c_ulong,C.c_ulong,C.c_ulong];lib.prctl.restype=C.c_int
            if lib.prctl(1,signal.SIGKILL,0,0,0):raise RuntimeError('cannot arm status worker parent-death signal')
            if os.getppid()!=parent:os._exit(0)
        from guard import NativeCameraStatus
        camera=NativeCameraStatus()
        for line in sys.stdin.buffer:
            sequence=int(line.strip());emit({'sequence':sequence,'state':camera.update()})
    except BaseException as error:
        try:emit({'error':type(error).__name__+': '+str(error)})
        except OSError:pass
    # Process death releases the Binder client; do not call a potentially stuck
    # native SDK destructor during recovery.
    os._exit(0)
