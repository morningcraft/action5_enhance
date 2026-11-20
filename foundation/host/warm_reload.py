"""Bounded native GUI warm-start intent and power-readiness admission."""
import json
import re
import hashlib
import os
from pathlib import Path
import secrets
import stat
import time

from file_transaction import File,current,durable_write,pin,sync_dir

ROOT=Path('/run/a5-warm-reload')
SYSTEM=Path('/run/systemd/system')
UNITS=('gui',)
LEASE_SECONDS=75
OVERRIDE='99-a5-warm-reload.conf'
READINESS_SECONDS=8


def boot_ns():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def private(path):
    path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if path.resolve()!=path or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError('invalid warm-reload directory')


def context_bytes(boot,state,nonce):
    files=json.dumps(state['files'],sort_keys=True,separators=(',',':')).encode()
    return json.dumps({'schema':1,'boot':boot,'files_sha256':hashlib.sha256(files).hexdigest(),
                       'nonce':nonce},sort_keys=True).encode()


def check_recovery_context(file,boot,state):
    try:
        context=json.loads(file.data) if file is not None and file.mode==0o600 else {}
        nonce=context.get('nonce','')
        if (not re.fullmatch(r'[a-f0-9]{32}',nonce) or
                file.data!=context_bytes(boot,state,nonce)):
            raise ValueError('context mismatch')
    except (ValueError,TypeError,AttributeError):
        raise RuntimeError('interrupted warm context does not match this boot and transaction') from None
    return context


def entry_file(folder,unit):
    return File(('[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B '+
                 str(folder/'warm_launch.py')+' '+unit+'\n').encode(),0o644)


class WarmReceiptPending(RuntimeError):
    """The native GUI has not reached its original boot-mode query yet."""


class WarmReload:
    def __init__(self, stage, service):
        self.stage=Path(stage)
        self.service=service
        self.folder=None
        self.overrides={}
        self.prepared_ns=None
        self.armed=False

    def display_ready(self,generation):
        self.service.prepare_idle_aod_exit(generation)
        for connector in ("card0-DSI-1","card0-DSI-2"):
            parent=Path("/sys/class/drm")/connector
            if (parent/"dpms").read_text().strip()!="On" or (parent/"status").read_text().strip()!="connected":
                raise RuntimeError("both GUI displays must remain active after reloading")

    def admit(self,generation):
        # Both displays must already be operating, and their current GUI
        # generation must have passed its OEM initial power policy.
        if self.service.native.service_generation()!=generation:
            raise RuntimeError('GUI generation changed before warm-reload admission')
        now_ticks=int(time.clock_gettime(time.CLOCK_BOOTTIME)*os.sysconf('SC_CLK_TCK'))
        for name in ('dji_gui_on_disp0','dji_gui_on_disp1'):
            rows=generation.get(name,())
            if len(rows)!=1 or not rows[0][1] or now_ticks-int(rows[0][1])<8*os.sysconf('SC_CLK_TCK'):
                raise RuntimeError('wait for the current GUI startup to settle before reloading')
        for connector in ('card0-DSI-1','card0-DSI-2'):
            parent=Path('/sys/class/drm')/connector
            if (parent/'dpms').read_text().strip()!='On' or (parent/'status').read_text().strip()!='connected':
                raise RuntimeError('wake both GUI displays before requesting a reload')
        collector=Path('/data/local/a5-2x/a5CLI/c5_ui_scene.py')
        if collector.is_file():
            scene=json.loads(self.service.command('/usr/bin/python3','-B',str(collector),'--collect',timeout=6))
            screens=scene.get('screens',[])
            if scene.get('status')!='complete' or len(screens)!=2:
                raise RuntimeError('read both running GUI states before reloading')
            for role,name in enumerate(('dji_gui_on_disp0','dji_gui_on_disp1')):
                screen=next((r for r in screens if r.get('display')==role),{})
                menu=screen.get('native_menu',{})
                if (screen.get('state')!='observed' or menu.get('current_page')!='liveview' or
                        menu.get('dialog_count')!=0 or
                        [list(row) for row in generation[name]]!=
                        [[str(screen.get('pid')),str(screen.get('start_ticks'))]]):
                    raise RuntimeError('GUI power or foreground state does not permit a reload')
        for unit in UNITS:
            path=SYSTEM/(unit+'.service.d')/OVERRIDE
            if os.path.lexists(path):raise RuntimeError('another warm GUI override already exists')
        for name in ('liba5_warm_reload.so','warm_launch.py'):
            file=current(self.stage/name)
            if file is None:raise ValueError('warm-reload runtime is missing from the verified stage')
        self.prepared_ns=boot_ns()

    def start(self):
        if self.prepared_ns is None or boot_ns()-self.prepared_ns>180_000_000_000:
            raise RuntimeError('warm-reload permission expired')
        private(ROOT)
        self.folder=ROOT/secrets.token_hex(16)
        private(self.folder)
        for name in ('liba5_warm_reload.so','warm_launch.py'):
            durable_write(self.folder/name,File(current(self.stage/name).data,0o600))
        intent={'schema':1,'boot':self.service.native.current_boot_id(),
                'token':self.folder.name,'expires_ns':boot_ns()+LEASE_SECONDS*1_000_000_000}
        durable_write(self.folder/'intent.json',File((json.dumps(intent)+'\n').encode(),0o600))
        for unit in UNITS:
            path=SYSTEM/(unit+'.service.d')/OVERRIDE
            path.parent.mkdir(parents=True,exist_ok=True)
            if path.parent.resolve()!=path.parent or os.path.lexists(path):
                raise RuntimeError('indirect or occupied GUI runtime override')
            data=entry_file(self.folder,unit)
            durable_write(path,data)
            self.overrides[path]=data
        self.service.command('systemctl','daemon-reload')
        self.check_entry()
        self.armed=True

    def check_entry(self):
        for unit in UNITS:
            effective=self.service.command('systemctl','show','--property=ExecStart','--value',unit)
            expected='argv[]=/usr/bin/python3 -B '+str(self.folder/'warm_launch.py')+' '+unit+' ;'
            if expected not in effective or 'path=/usr/bin/python3 ;' not in effective:
                raise RuntimeError('warm GUI launch was overridden by another service configuration')

    def retire_recovery(self,context):
        # Called while the package lock is held, after binding the old nonce to
        # this exact pending transaction and boot. Never overwrite a foreign entry.
        folder=ROOT/context['nonce']
        for unit in UNITS:
            path=SYSTEM/(unit+'.service.d')/OVERRIDE
            file=current(path)
            if file is not None:
                if file!=entry_file(folder,unit):
                    raise RuntimeError('interrupted warm entry changed outside this transaction')
                path.unlink()
                sync_dir(path.parent)
        if folder.exists():
            private(folder)
            for name in ('intent.json','gui-0.lease'):
                (folder/name).unlink(missing_ok=True)
        self.service.command('systemctl','daemon-reload')

    def verify(self,generation):
        if self.folder is None:
            raise RuntimeError('warm-reload not armed')
        details={}
        for role,name in enumerate(('dji_gui_on_disp0',)):
            pid,ticks=generation[name][0]
            file=current(self.folder/f'gui-{role}.ack')
            if file is None:raise WarmReceiptPending('GUI warm-start receipt is not available yet')
            fields=file.data.decode().split()
            if (len(fields)!=4 or fields[:2]!=[str(pid),str(ticks)] or
                    fields[2] not in ('0','1','8') or fields[3]!='0'):
                raise RuntimeError('GUI warm-start receipt does not match the current generation')
            details[name]={'pid':str(pid),'start_ticks':str(ticks),'original_mode':int(fields[2]),'effective_mode':0}
        return details

    def close(self):
        self.armed=False
        for path,written in tuple(self.overrides.items()):
            if current(path)!=written:
                raise RuntimeError('warm-reload runtime override changed')
            path.unlink()
            sync_dir(path.parent)
            self.overrides.pop(path)
        if self.folder:
            (self.folder/'intent.json').unlink(missing_ok=True)
            for lease in self.folder.glob('gui-*.lease'):
                lease.unlink(missing_ok=True)
            # Keep tiny mapped binaries and startup receipts until this boot
            # ends. They disappear with tmpfs and have no active background task.
        self.service.command('systemctl','daemon-reload')

