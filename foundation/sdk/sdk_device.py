"""Install explicit SDK tools with the existing durable file transaction engine."""
import ctypes
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import uuid

from a5_sdk import foundation_health
from file_transaction import File, Transaction, current, durable_write, pin, sync_dir
from lifecycle import read_state
from manifest import load, namespace, describe, NAMES, MINIMUM
from packages import json_bytes


class SDKDevice:
    def __init__(self, root, store):
        self.root = Path(root).resolve(strict=True)
        self.store = Path(store)
        self.store.mkdir(mode=0o700, exist_ok=True)
        info = self.store.lstat()
        if self.store.resolve() != self.store or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("invalid SDK transaction directory")

    def transaction(self, tool):
        folder = self.store / Path(namespace(tool)).name
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.resolve() != folder or folder.stat().st_uid != os.geteuid() or folder.stat().st_mode & 0o077:
            raise ValueError("invalid SDK tool journal")
        scope = {f"{namespace(tool)}/{name}" for name in (*NAMES,"installed.json")}
        return Transaction(self.root, folder/"pending", scope)

    @contextmanager
    def lock(self, tx):
        path = tx.journal.parent/"operation.lock"
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError("invalid SDK operation lock")
            if ctypes.CDLL(None, use_errno=True).flock(fd, 2 | 4):
                raise RuntimeError("SDK operation already active")
            yield
        finally:
            os.close(fd)

    def baseline(self):
        state = read_state(self.root)
        version = tuple(map(int,state.get("foundation",{}).get("version","0.0.0").split(".")))
        if not MINIMUM <= version < (0,6,0):
            raise RuntimeError("SDK requires Foundation >=0.4.2,<0.6.0")
        response = foundation_health(self.root)
        if not response["ready"]:
            raise RuntimeError("Foundation is not ready")
        return response

    def check_dependency(self,doc,baseline):
        version=tuple(map(int,baseline['packages']['foundation'].split('.')))
        upper=(0,5,0) if doc.get('requires',{}).get('foundation')=='>=0.4.2,<0.5.0' else (0,6,0)
        if not MINIMUM<=version<upper:raise RuntimeError('SDK tool Foundation dependency is not satisfied; repackage or uninstall it')

    def installed(self, tool, tx):
        marker = f"{namespace(tool)}/installed.json"
        raw = current(tx.target(marker))
        if raw is None:
            return None, {}
        doc = json.loads(raw.data)
        if raw.mode != 0o600 or doc.get("id") != tool:
            raise ValueError("SDK installation record differs")
        files = {f"{namespace(tool)}/{name}":current(tx.target(f"{namespace(tool)}/{name}"))
                 for name in NAMES}
        if any(f is None for f in files.values()) or describe(tool,doc["version"],files,doc.get("requires",{}).get("foundation")) != doc:
            raise ValueError("SDK installed payload differs")
        return doc,{**files,marker:raw}

    def close(self,tx,state):
        saved=tx.journal.with_name(f'{state["phase"]}-{uuid.uuid4().hex}')
        tx.journal.rename(saved)
        sync_dir(saved.parent)
        return str(saved.relative_to(self.root))

    def change(self, tool, archive=None, *, after_write=None):
        tx=self.transaction(tool)
        marker=f"{namespace(tool)}/installed.json"
        with self.lock(tx):
            if os.path.lexists(tx.journal):
                raise RuntimeError("recover the pending SDK transaction first")
            before=self.baseline()
            prior, previous=self.installed(tool,tx)
            if archive is None:
                if prior is None: raise ValueError("SDK tool is not installed")
                planned={name:None for name in previous}
            else:
                doc, payload=load(archive)
                if doc["id"]!=tool:raise ValueError("SDK tool ID does not match plan")
                self.check_dependency(doc,before)
                if prior and prior["version"]==doc["version"] and prior!=doc:
                    raise ValueError("change the version before replacing SDK contents")
                planned={**payload,marker:File(json_bytes(doc),0o600)}
            tx.prepare(planned,{key:pin(previous.get(key)) for key in planned})
            try:
                tx.apply(after_write)
                if self.baseline()!=before:
                    raise RuntimeError("Foundation health changed during SDK transaction")
                tx.commit(True)
            except Exception:
                state=tx.rollback()
                self.close(tx,state)
                raise
            return {"phase":"committed","id":tool,"installed":archive is not None,
                    "foundation":before,"receipt":self.close(tx,{"phase":"committed"})}

    def recover(self,tool):
        tx=self.transaction(tool)
        with self.lock(tx):
            if not os.path.lexists(tx.journal): return {"phase":"no-pending"}
            if not tx.state_file.is_file():
                state={"phase":"discarded-preparation"}
            else:
                state=tx.load()
                if state["phase"]!="committed":state=tx.rollback()
            return {"phase":state["phase"],"receipt":self.close(tx,state)}

    def status(self,tool):
        tx=self.transaction(tool)
        with self.lock(tx):
            if os.path.lexists(tx.journal):
                return {"id":tool,"pending":True}
            doc,_=self.installed(tool,tx)
            return {"id":tool,"pending":False,"installed":doc["version"] if doc else None}

    def run(self,tool):
        tx=self.transaction(tool)
        with self.lock(tx):
            if os.path.lexists(tx.journal):
                raise RuntimeError("SDK transaction pending")
            doc,_=self.installed(tool,tx)
            if doc is None:raise ValueError("SDK tool is not installed")
            self.check_dependency(doc,self.baseline())
            # No service start or implicit callback. Only an operator invocation runs an entry.
            output=subprocess.run([sys.executable,"-I","-B","-c",
                "import sys,runpy; sys.path.insert(0,sys.argv[1]); sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name='__main__')",
                str(self.root/namespace(tool)),str(tx.target(doc["entry"])),"--root",str(self.root)],
                check=True,capture_output=True,timeout=5)
            result=json.loads(output.stdout)
            encoded=json_bytes(result)
            if len(encoded)>16*1024:raise ValueError("SDK response exceeds 16 KiB")
            base=self.root/"run/a5-2x"
            if base.resolve(strict=True)!=base or base.stat().st_uid!=os.getuid():
                raise ValueError("invalid Foundation runtime directory")
            runtime=base/"sdk"/tool
            for path in (runtime.parent,runtime):
                path.mkdir(mode=0o700,exist_ok=True)
                if path.resolve()!=path or path.stat().st_uid!=os.getuid():
                    raise ValueError("invalid SDK receipt directory")
            durable_write(runtime/"last-result.json",File(encoded,0o600))
            return result
