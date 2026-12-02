"""Offline subprocess harness; never connects to a device or mutates Python."""
import sys
# Enforce the absence condition before importing compat or subprocess helpers.
class Missing:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('fcntl', 'mmap', 'resource'):
            raise ModuleNotFoundError('forced absent: ' + fullname, name=fullname)
for name in ('fcntl', 'mmap', 'resource'):
    sys.modules.pop(name, None)
sys.meta_path.insert(0, Missing())
import ast
import array
import ctypes as C
import errno
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
import compat as api

SIZE = 16 * 1024 * 1024


def child(mode, args):
    if mode == 'lock':
        fd = os.open(args[0], os.O_RDWR)
        try:
            try:api.flock(fd, api.LOCK_EX | api.LOCK_NB)
            except BlockingIOError:
                print('blocked', flush=True);return
            print('acquired', flush=True)
        finally:os.close(fd)
    elif mode == 'fd-copy':
        channel = socket.socket(fileno=int(args[0]))
        data, anc, flags, address = channel.recvmsg(1, socket.CMSG_SPACE(2 * array.array('i').itemsize))
        assert data == b'F' and not flags
        fds = array.array('i')
        for level, kind, raw in anc:
            assert (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS)
            fds.frombytes(raw)
        assert len(fds) == 2
        with api.SharedMap(fds[0], SIZE, api.ACCESS_READ) as source, api.SharedMap(fds[1], SIZE) as output:
            assert source[:4] == b'abcd'
            with source.borrow() as pointer:
                assert C.string_at(pointer, 4) == b'abcd'
            output[:4] = source[:4][::-1]
        for fd in fds:os.close(fd)
        channel.sendall(b'OK');channel.close()
    elif mode == 'readonly-fault':
        api.setrlimit(api.RLIMIT_CORE, (0, 0))
        with api.SharedMap(int(args[0]), SIZE, api.ACCESS_READ) as region:
            with region.borrow() as pointer:C.memset(pointer, 0, 1)
        raise AssertionError('read-only page accepted a native write')
    elif mode == 'limits':
        api.setrlimit(api.RLIMIT_CORE, (0, 0));api.setrlimit(api.RLIMIT_FSIZE, (0, 0))
        api.setrlimit(api.RLIMIT_NOFILE, (64, 64))
        assert api.getrlimit(api.RLIMIT_CORE) == (0, 0)
        assert api.getrlimit(api.RLIMIT_FSIZE) == (0, 0)
        assert api.getrlimit(api.RLIMIT_NOFILE) == (64, 64)
        fds=[]
        try:
            for _ in range(100):fds.append(os.open('/dev/null', os.O_RDONLY))
        except OSError as error:assert error.errno == errno.EMFILE
        else:raise AssertionError('NOFILE not enforced')
        finally:
            for fd in fds:os.close(fd)
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        try:os.write(int(args[0]), b'x')
        except OSError as error:assert error.errno == errno.EFBIG
        else:raise AssertionError('FSIZE not enforced')
        print('limits-enforced')
    elif mode == 'as-limit':
        if sys.platform != 'linux':raise AssertionError('Linux only')
        limit=256*1024*1024
        api.setrlimit(api.RLIMIT_AS, (limit, limit));assert api.getrlimit(api.RLIMIT_AS)==(limit,limit)
        result=api.LIBC.mmap(None,2*limit,api.PROT_READ|api.PROT_WRITE,0x22,-1,0)
        if result!=C.c_void_p(-1).value:
            api.LIBC.munmap(result,2*limit);raise AssertionError('AS not enforced')
        assert C.get_errno()==errno.ENOMEM
        print('as-enforced')
    else:raise ValueError('unknown local fixture')


def invoke(mode, *args, pass_fds=()):
    return subprocess.run([sys.executable, '-I', '-B', '-c',
        'import sys,runpy;sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0]+"/verify.py",run_name="__main__")',
        str(Path(__file__).resolve().parent), mode, *map(str,args)], pass_fds=pass_fds, capture_output=True, timeout=15)


def main():
    results=[]
    for name in ('fcntl','mmap','resource'):
        try:__import__(name)
        except ModuleNotFoundError:pass
        else:raise AssertionError('native extension accidentally imported')
    results.append('forced missing modules: imports rejected; compat imports successfully')
    for file in Path(__file__).parent.glob('*.py'):
        ast.parse(file.read_text(),feature_version=(3,10))
    parent_limits={name:api.getrlimit(getattr(api,name)) for name in ('RLIMIT_CORE','RLIMIT_FSIZE','RLIMIT_NOFILE','RLIMIT_AS')}
    with tempfile.TemporaryDirectory(prefix='a5-compat-spike-') as temp:
        root=Path(temp);lock=root/'lock';lock.touch();fd=os.open(lock,os.O_RDWR);duplicate=os.dup(fd)
        try:
            api.flock(fd,api.LOCK_EX|api.LOCK_NB)
            p=invoke('lock',lock);assert p.returncode==0 and p.stdout.strip()==b'blocked',p.stderr
            os.close(fd);fd=None
            p=invoke('lock',lock);assert p.returncode==0 and p.stdout.strip()==b'blocked',p.stderr
            os.close(duplicate);duplicate=None
            p=invoke('lock',lock);assert p.returncode==0 and p.stdout.strip()==b'acquired',p.stderr
        finally:
            if fd is not None:os.close(fd)
            if duplicate is not None:os.close(duplicate)
        # Kernel releases a lock even if the owning process exits without unlock.
        script='import sys,os;sys.path.insert(0,sys.argv[1]);import compat as a;f=os.open(sys.argv[2],os.O_RDWR);a.flock(f,a.LOCK_EX);print("ready",flush=True);sys.stdin.readline();os._exit(0)'
        owner=subprocess.Popen([sys.executable,'-I','-B','-c',script,str(Path(__file__).parent),str(lock)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            assert owner.stdout.readline()==b'ready\n'
            blocked=invoke('lock',lock);assert blocked.stdout.strip()==b'blocked'
            owner.communicate(b'quit\n',timeout=5);assert owner.returncode==0
            assert invoke('lock',lock).stdout.strip()==b'acquired'
        finally:
            if owner.poll() is None:owner.kill();owner.communicate()
        results.append('flock: cross-process conflict, dup lifetime, owner exit release')
        # A sparse private fixture checks the off_t ABI above 32-bit range.
        sparse=os.open(root/'sparse-offset',os.O_RDWR|os.O_CREAT,0o600)
        try:
            offset=1<<32;page=os.sysconf('SC_PAGE_SIZE');os.ftruncate(sparse,offset+page)
            with api.SharedMap(sparse,page,offset=offset) as region:region[:4]=b'off8'
            assert os.pread(sparse,4,offset)==b'off8'
            assert os.pread(sparse,4,0)==b'\0'*4
        finally:os.close(sparse)
        results.append('mmap: sparse file offset 4GiB verifies 64-bit off_t call')
        source_path=root/'input';out_path=root/'output'
        source_fd=os.open(source_path,os.O_RDWR|os.O_CREAT,0o600);out_fd=os.open(out_path,os.O_RDWR|os.O_CREAT,0o600)
        os.ftruncate(source_fd,SIZE);os.ftruncate(out_fd,SIZE)
        readonly=os.open(source_path,os.O_RDONLY)
        try:
            with api.SharedMap(source_fd,SIZE) as source,api.SharedMap(out_fd,SIZE,api.ACCESS_READ) as output:
                source[:4]=b'abcd'
                a,b=socket.socketpair();a.settimeout(10)
                process=subprocess.Popen([sys.executable,'-I','-B','-c','import sys,runpy;sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0]+"/verify.py",run_name="__main__")',str(Path(__file__).parent),'fd-copy',str(b.fileno())],pass_fds=(b.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                try:
                    b.close();a.sendmsg([b'F'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[readonly,out_fd]))])
                    assert a.recv(2)==b'OK';stdout,stderr=process.communicate(timeout=10);assert process.returncode==0,stderr
                finally:
                    a.close();b.close()
                    if process.poll() is None:process.kill();process.communicate()
                assert output[:4]==b'dcba' and source[:4]==b'abcd'
                try:output[:1]=b'x'
                except TypeError:pass
                else:raise AssertionError('Python RO not enforced')
                with source.borrow() as pointer:
                    try:source.close()
                    except BufferError:pass
                    else:raise AssertionError('active pointer loan unmapped')
                try:memoryview(source)
                except TypeError:pass
                else:raise AssertionError('unexpected buffer protocol')
            fault=invoke('readonly-fault',readonly,pass_fds=(readonly,))
            assert fault.returncode in (-signal.SIGSEGV,-signal.SIGBUS),fault.stderr
            assert os.pread(readonly,4,0)==b'abcd'
            for args in [(readonly,SIZE,api.ACCESS_WRITE),(source_fd,SIZE+1),(source_fd,0),(source_fd,True)]:
                try:api.SharedMap(*args)
                except (OSError,ValueError):pass
                else:raise AssertionError('invalid mapping accepted')
            try:source[:1]
            except ValueError:pass
            else:raise AssertionError('read after unmap')
            source.close()  # idempotent
            results.append('mmap: SCM_RIGHTS two 16MiB regions, cross-process data, RO native fault, bounds/loan/close')
            limits=invoke('limits',out_fd,pass_fds=(out_fd,));assert limits.returncode==0,limits.stderr
            results.append('resource: child CORE=0/FSIZE=0/NOFILE=64; EFBIG/EMFILE kernel enforced')
        finally:os.close(source_fd);os.close(out_fd);os.close(readonly)
    skipped=[]
    if sys.platform=='linux':
        result=invoke('as-limit');assert result.returncode==0,result.stderr
        results.append('resource: child Linux AS=256MiB, allocation fails ENOMEM')
    else:skipped.append('Linux RLIMIT_AS enforcement not run on Darwin')
    for name,expected in parent_limits.items():assert api.getrlimit(getattr(api,name))==expected
    for call in (lambda:api.flock(-1,api.LOCK_EX),lambda:api.flock(0,999),lambda:api.setrlimit(api.RLIMIT_NOFILE,(2,1)),lambda:api.setrlimit(999,(0,0))):
        try:call()
        except ValueError:pass
        else:raise AssertionError('invalid syscall arguments accepted')
    print(json.dumps({'platform':sys.platform,'machine':os.uname().machine,'python':sys.version.split()[0],'abi':{'pointer':C.sizeof(C.c_void_p),'off_t':C.sizeof(C.c_int64),'rlimit_struct':C.sizeof(api.Rlimit)},'passed':results,'skipped':skipped,'parent_limits_unchanged':True,'missing_extensions_simulated':True,'camera_operations':False,'compiled_extensions':False},indent=2))


if __name__=='__main__':
    if len(sys.argv)>1:child(sys.argv[1],sys.argv[2:])
    else:main()
