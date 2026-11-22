"""Typed a5CLI -> approved native device-command adapter. No shell dispatch."""
import argparse
import array
import json
import mmap
import os
from pathlib import Path
import socket
import stat
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from capability_manifest import PROFILE,canonical,decode,identifier
from capability_slots import owned,MAX_BYTES

MESSAGE=struct.Struct('<11I');REPLY=struct.Struct('<i6I')


def execute(root,package,name,payload):
    import re
    root=Path(root).resolve(strict=True);identifier(package)
    if not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9-]{0,63}',name) or not isinstance(payload,dict):raise ValueError('invalid SDK command request')
    if root==Path('/'):
        policy=decode(owned(root,root/'data/local/a5-2x/foundation/native-adapters.json',4096,0o644))
        if policy.get('enabled') is not True:raise RuntimeError('target SDK adapters are disabled pending device acceptance')
    else:
        marker=decode(owned(root,root/'.a5-native-fixture.json',4096,0o600))
        if marker.get('schema')!=1 or marker.get('profile')!=PROFILE:raise ValueError('explicit native fixture required')
    path=root/'run/a5-2x/sdk/native.sock'
    if path.resolve()!=path:raise ValueError('indirect SDK command endpoint')
    info=path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600:raise ValueError('unowned SDK command endpoint')
    metadata=canonical({'package_id':package,'input':payload}).rstrip(b'\n');command=name.encode()
    if len(metadata)>16384:raise ValueError('SDK command input exceeds limit')
    fds=[];regions=[]
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(5);conn.connect(str(path))
            first,anc,flags,_=conn.recvmsg(1,socket.CMSG_SPACE(8))
            for level,kind,data in anc:
                if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                    values=array.array('i');values.frombytes(data[:len(data)//values.itemsize*values.itemsize]);fds.extend(values)
            if first!=b'S' or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) or len(fds)!=2:raise ValueError('invalid SDK region handshake')
            for fd in fds:
                st=os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_size!=MAX_BYTES:raise ValueError('invalid SDK command region')
            source=mmap.mmap(fds[0],MAX_BYTES,access=mmap.ACCESS_WRITE);regions.append(source)
            output=mmap.mmap(fds[1],MAX_BYTES,access=mmap.ACCESS_READ);regions.append(output)
            source[:len(command)+len(metadata)]=command+metadata
            conn.sendall(MESSAGE.pack(0x41355332,1,8,0,0,0,1,0,16384,len(command),len(metadata)))
            reply=b''
            while len(reply)<REPLY.size:
                part=conn.recv(REPLY.size-len(reply))
                if not part:raise RuntimeError('SDK command disconnected')
                reply+=part
            code,size,*_=REPLY.unpack(reply)
            if code!=0:raise RuntimeError('SDK command failed or unavailable: '+str(code))
            if size>16384:raise ValueError('SDK command reply exceeds limit')
            result=decode(output[:size])
            if not isinstance(result,dict):raise ValueError('SDK command must return an object')
            return result
    finally:
        for region in regions:region.close()
        for fd in fds:os.close(fd)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=Path('/'));parser.add_argument('--package',required=True);parser.add_argument('--command',required=True)
    args=parser.parse_args()
    try:
        raw=sys.stdin.buffer.read(12001)
        if len(raw)>12000:raise ValueError('SDK command stdin exceeds limit')
        result=execute(args.root,args.package,args.command,decode(raw or b'{}'))
        print(json.dumps({'ok':True,'result':result},ensure_ascii=False));return 0
    except (OSError,RuntimeError,ValueError,KeyError) as error:
        print(json.dumps({'ok':False,'fallback':True,'error':str(error)},ensure_ascii=False));return 1

if __name__=='__main__':raise SystemExit(main())
