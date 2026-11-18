#!/usr/bin/env python3
"""Camera-local consistent read-only source backup, never edits media DB."""
import argparse
import ctypes as C
from pathlib import Path
import os

def snapshot(target):
    source='/mnt/media_rw/emulated/MISC/AC004.db'
    out=Path(target)
    if out.exists() or out.parent!=Path('/run/a5-2x'):raise ValueError('new private target required')
    l=C.CDLL('libsqlite3.so.0')
    for name,args,result in [
        ('sqlite3_open_v2',[C.c_char_p,C.POINTER(C.c_void_p),C.c_int,C.c_char_p],C.c_int),
        ('sqlite3_close',[C.c_void_p],C.c_int),
        ('sqlite3_backup_init',[C.c_void_p,C.c_char_p,C.c_void_p,C.c_char_p],C.c_void_p),
        ('sqlite3_backup_step',[C.c_void_p,C.c_int],C.c_int),
        ('sqlite3_backup_finish',[C.c_void_p],C.c_int)]:
        f=getattr(l,name);f.argtypes=args;f.restype=result
    src=C.c_void_p();dst=C.c_void_p();backup=None
    try:
        if l.sqlite3_open_v2(os.fsencode(source),C.byref(src),1,None):raise RuntimeError('read-only source open')
        if l.sqlite3_open_v2(os.fsencode(out),C.byref(dst),2|4,None):raise RuntimeError('private target open')
        backup=l.sqlite3_backup_init(dst,b'main',src,b'main')
        if not backup:raise RuntimeError('backup init')
        rc=l.sqlite3_backup_step(backup,-1)
        if rc!=101:raise RuntimeError('backup step '+str(rc))
        rc=l.sqlite3_backup_finish(backup);backup=None
        if rc:raise RuntimeError('backup finish '+str(rc))
    finally:
        if backup:l.sqlite3_backup_finish(backup)
        if dst.value:l.sqlite3_close(dst)
        if src.value:l.sqlite3_close(src)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('target');snapshot(p.parse_args().target)
