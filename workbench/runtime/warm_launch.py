"""Execute one native GUI from a bounded installer-owned warm-reload intent."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

ROOT=Path('/run/a5-warm-reload')
BASE=Path('/data/local/a5-2x')
RUN=Path('/run/a5-2x')
PROGRAMS={'gui':('/usr/bin/dji_gui_on_disp0',0)}


def regular(path,limit):
    if path.resolve(strict=True)!=path:
        raise ValueError('indirect warm-launch input')
    info=path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077 or info.st_size>limit:
        raise ValueError('unsafe warm-launch input')
    return path.read_bytes()


def launch(program, shim=None, lease=None, folder=None):
    env=dict(os.environ)
    for key in ("A5_DEVTOOLS_UI", "A5_WARM_GUI_LEASE", "A5_WARM_GUI_TOKEN", "A5_WARM_GUI_ACK"):
        env.pop(key,None)
    paths=[]
    if shim is not None:
        paths.append(str(shim))
        env.update(A5_WARM_GUI_LEASE=str(lease),A5_WARM_GUI_TOKEN=folder.name,
                   A5_WARM_GUI_ACK=str(lease.with_suffix(".ack")))
    if (RUN/"enabled").is_file():paths.append(str(BASE/"liba5_2x_gui.so"))
    elif (RUN/"foundation-scene.enabled").is_file():paths.append(str(BASE/"foundation/liba5_gui_scene.so"))
    paths.append("libqcom_adapter.so")
    if (RUN/"devtools-ui.enabled").is_file():env["A5_DEVTOOLS_UI"]="1"
    env["LD_PRELOAD"]=":".join(paths)
    os.execve(program,[program],env)


def arm(display):
    folder=Path(__file__).resolve().parent
    if os.getuid()!=0 or folder.parent!=ROOT or not re.fullmatch(r'[a-f0-9]{32}',folder.name):
        raise ValueError('invalid warm-launch directory')
    intent=json.loads(regular(folder/'intent.json',8192))
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    now=time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    if (intent.get('schema')!=1 or intent['boot']!=boot or intent['token']!=folder.name or
            not now<intent['expires_ns']<=now+90_000_000_000):
        raise ValueError('warm-launch intent expired')
    pid=os.getpid()
    ticks=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19]
    deadline=now+20_000_000_000
    lease=folder/f'gui-{display}.lease'
    lease.write_text(f'A5_WARM_GUI1 {boot} {folder.name} {deadline} {pid} {ticks} {display}\n')
    lease.chmod(0o600)
    return folder,lease


def main():
    program,display=PROGRAMS[sys.argv[1]]
    try:
        folder,lease=arm(display)
    except (OSError,ValueError,KeyError,TypeError):
        # An interrupted/expired transaction must retain ordinary OEM startup.
        # The /run override also vanishes at the next real system boot.
        return launch(program)
    launch(program,folder/'liba5_warm_reload.so',lease,folder)


if __name__=='__main__':
    main()
