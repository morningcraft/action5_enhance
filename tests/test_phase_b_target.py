"""Fixture-only protocol tests for the fixed Phase B target helper."""
import io
import os
import signal
import select
import socket
import subprocess
from types import SimpleNamespace
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workbench"))
sys.path.insert(0, str(ROOT / "tests"))
import phase_b_target as target
import test_preview_session as preview_fixture
from test_native_runtime import CRYPTO, put
from candidate_policy import make_target_config, make_phase_b_policy
from capability_manifest import canonical, decode
from capability_crypto import SPKI, public_key


class Approval:
    def __init__(self):self.expires_at=int(time.time())+60
    boot = "fixture-boot"
    nonce = "a" * 32
    expires_at = int(time.time()) + 60
    policy_sha256 = "b" * 64
    archive_sha256 = "c" * 64


class Manager:
    def status(self):
        return {"packages": {"sdk-example-preview-marker": {"loaded": True}}}
    refresh_status = status


class Session:
    def __init__(self, *_args): self.manager = Manager(); self.closed = False
    def start(self): return {"preview_only": True}
    def adopt_lock(self,fd):self.lock_fd=fd
    def close(self):
        self.closed=True
        if getattr(self,'lock_fd',None) is not None:os.close(self.lock_fd);self.lock_fd=None


class TargetHelperTests(unittest.TestCase):
    def stage(self, root, *, command="stop\n", extra=False):
        (root/".transactions").mkdir(mode=0o700,exist_ok=True)
        nonce = "a" * 32
        stage = root / "run/a5-2x" / (target.STAGE_PREFIX + nonce)
        stage.mkdir(parents=True, mode=0o700)
        operator = {"schema": 1, "phase": "B-adapter-acceptance", "profile": "ac204-b4deabe-5.15.123-ab602",
                    "camera_id": "A1B2C3D4", "policy_sha256": "", "boot": "fixture-boot", "nonce": nonce,
                    "issued_at": int(time.time()), "expires_at": int(time.time()) + 10, "operator_confirmed": True}
        docs = {"target.py": b"x", "release.json": json.dumps({"version": target.VERSION, "workbench": target.VERSION}).encode(),
                "release.json.sig": b"s" * 64, "phase-b-preview.json": json.dumps({"version": target.VERSION, "cohort": {"foundation":"0.5.3","a5CLI":"0.5.2","photo-enhance":"0.5.2","devtools-ui":"0.5.2"}}).encode(),
                "phase-b-preview.json.sig": b"s" * 64, "build.json": json.dumps({"target_test_policy":{"version":target.VERSION},"phase_b_policy":{"version":target.VERSION}}).encode(), "build.json.sig": b"s" * 64,
                "sdk-example-preview-marker-0.1.0.tar.gz": b"m", "sdk-example-preview-marker-0.1.0.tar.gz.sig": b"s" * 64}
        operator["policy_sha256"] = target.hashlib.sha256(docs["phase-b-preview.json"]).hexdigest()
        docs["operator.json"] = json.dumps(operator).encode()
        files = {name: {"sha256": target.hashlib.sha256(raw).hexdigest(), "bytes": len(raw)} for name, raw in docs.items()}
        docs["request.json"] = json.dumps({"schema": 1, "duration": 10, "operator": operator, "files": files}).encode()
        for name, raw in docs.items():
            path = stage / name; path.write_bytes(raw); path.chmod(0o600)
        if extra: (stage / "extra").write_text("no")
        return stage, io.StringIO(command)

    def probe(self, root, preview=False):
        return {"architecture":"aarch64", "data_free_bytes":1024**3,"data_free_inodes":10000,"run_free_bytes":1024**3,"run_free_inodes":10000,"camera_id":"A1B2C3D4", "boot":"fixture-boot", "installed":{"foundation":"0.5.3","a5CLI":"0.5.2","photo-enhance":"0.5.2","devtools-ui":"0.5.2"}, "ready":True, "pending":False, "native_registered":False, "preview_present":preview, "native_service_present":False, "production_policy_sha256":"d" * 64, "native_ledger_sha256":None}

    def test_stop_emits_strict_start_status_end(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve(); stage, source = self.stage(root); out = io.StringIO()
            with patch.object(target, "_probe", side_effect=lambda r, f: self.probe(r)), patch.object(target, "_production_is_off", return_value=True), patch.object(target, "_runtime_import", return_value=(lambda *a, **k: Approval(), Session)):
                result = target.serve(stage, source, out, root=root, fixture=True, poll_seconds=0, session_factory=Session)
            rows = [json.loads(line) for line in out.getvalue().splitlines()]
            self.assertEqual([row["event"] for row in rows], ["START", "STATUS", "END"])
            self.assertEqual(set(rows[1]), {"event","session","expires_at","status"})
            self.assertEqual(rows[-1]["status"], "closed"); self.assertEqual(rows[-1]["reason"], "stop"); self.assertTrue(result["clean"])

    def test_extra_path_and_bad_command_fail_closed(self):
        for command, extra in (("shell\n", False), ("stop\n", True), ("x" * 65 + "\n", False)):
            with self.subTest(command=command[:5], extra=extra), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve(); stage, source = self.stage(root, command=command, extra=extra); out = io.StringIO()
                with patch.object(target, "_probe", side_effect=lambda r, f: self.probe(r)), patch.object(target, "_production_is_off", return_value=True), patch.object(target, "_runtime_import", return_value=(lambda *a, **k: Approval(), Session)):
                    target.serve(stage, source, out, root=root, fixture=True, poll_seconds=0, session_factory=Session)
                end = json.loads(out.getvalue().splitlines()[-1]); self.assertEqual(end["event"], "END")
                if extra: self.assertIsNone(end["session"])

    def test_probe_source_requires_explicit_fixture_marker(self):
        scope = {}; exec(target.PROBE_SOURCE, scope)
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(ValueError):
            scope["inspect_device"](temp, True)


    def test_monotonic_deadline_caps_session_after_device_wall_clock_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve();stage,source=self.stage(root);out=io.StringIO();ticks=iter([100,111])
            with patch.object(target,'_probe',side_effect=lambda r,f:self.probe(r)),patch.object(target,'_production_is_off',return_value=True),patch.object(target,'_runtime_import',return_value=(lambda *a,**k:Approval(),Session)):
                result=target.serve(stage,source,out,root=root,fixture=True,session_factory=Session,clock=lambda:time.time()-1000,monotonic=lambda:next(ticks),poll_seconds=0)
            self.assertEqual(result['reason'],'expired');self.assertEqual(result['status'],'closed');self.assertFalse(stage.exists())


class TargetBoundaryRegressionTests(unittest.TestCase):
    def test_pipe_fragments_coalesced_commands_and_bounded_unknown_prefix(self):
        readfd,writefd=os.pipe()
        with os.fdopen(readfd,'rb',buffering=0) as source:
            reader=target.CommandReader(source)
            try:
                os.write(writefd,b'sta');self.assertIsNone(reader.read(0))
                os.write(writefd,b'tus\nstop\n')
                self.assertEqual(reader.read(0),'status\n');self.assertEqual(reader.read(0),'stop\n')
                os.write(writefd,b'x'*65)
                with self.assertRaises(ValueError):reader.read(0)
            finally:os.close(writefd)

    def test_pseudo_file_size_is_not_payload_length(self):
        scope={};exec(target.PROBE_SOURCE,scope)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve();file=root/'virtual';file.write_bytes(b'value\n');file.chmod(0o600)
            original=Path.stat
            def fake(path,*a,**kw):
                info=original(path,*a,**kw)
                if path==file:
                    return SimpleNamespace(st_mode=info.st_mode,st_uid=info.st_uid,st_size=4096,st_nlink=info.st_nlink,st_dev=info.st_dev,st_ino=info.st_ino)
                return info
            with patch.object(Path,'stat',fake):
                self.assertEqual(scope['_pb_read'](root,'virtual',4096,True),b'value\n')
                with self.assertRaises(ValueError):scope['_pb_read'](root,'virtual',4096,False)

    def test_close_exception_does_not_skip_other_owned_resources(self):
        called=[]
        def raising():called.append('close');raise RuntimeError('injected')
        process=SimpleNamespace(poll=lambda:None,wait=lambda timeout:called.append('wait'))
        executor=SimpleNamespace(process=process,abort=lambda:called.append('abort'))
        manager=SimpleNamespace(executors={'marker':executor},stop_writer=SimpleNamespace(set=lambda:called.append('writer-stop')),writer=None)
        broker=SimpleNamespace(close=raising)
        session=SimpleNamespace(close=raising,manager=manager,broker=broker,timer=SimpleNamespace(cancel=lambda:called.append('timer')),hint_inode=None,lock_fd=None)
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(target._close_session(session,Path(temp)))
        for item in ('abort','wait','timer','writer-stop'):self.assertIn(item,called)


    def test_timer_is_joined_before_mutable_resource_snapshot(self):
        order=[]
        class LiveExecutors:
            def values(self):
                self.assert_joined=order[-1]=='join'
                if not self.assert_joined:raise AssertionError('snapshot raced timer')
                return ()
        timer=SimpleNamespace(cancel=lambda:order.append('cancel'),join=lambda timeout:order.append('join'),is_alive=lambda:False)
        session=SimpleNamespace(timer=timer,manager=SimpleNamespace(executors=LiveExecutors(),writer=None,stop_writer=None),broker=None,hint_inode=None,lock_fd=None,close=lambda:order.append('close'))
        with tempfile.TemporaryDirectory() as temp:self.assertTrue(target._close_session(session,Path(temp)))
        self.assertEqual(order[:2],['cancel','join'])


class SignedTargetHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): preview_fixture.PreviewSessionTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls): preview_fixture.PreviewSessionTests.tearDownClass.__func__(cls)
    setUp = preview_fixture.PreviewSessionTests.setUp
    tearDown = preview_fixture.PreviewSessionTests.tearDown
    signatures = preview_fixture.PreviewSessionTests.signatures
    signed_project = preview_fixture.PreviewSessionTests.signed_project

    def _stage(self, command="stop\n", *, nonce="b" * 32, corrupt=False):
        if not hasattr(self,"_signed_evidence"):
            self._signed_evidence=preview_fixture.PreviewSessionTests.evidence(self)
        release, _, _, archive, marker_sig, key = self._signed_evidence
        target_doc = make_target_config(target.VERSION, release["profile"])
        policy = make_phase_b_policy(target.VERSION, target_doc["profile"], target.hashlib.sha256(archive).hexdigest())
        release = {**target_doc, "workbench": target.VERSION, "signing": "project-release-ed25519", "phase_b_policy": policy,
                   "public_key_spki_sha256": target.hashlib.sha256(SPKI + public_key(key)).hexdigest(), "native_package": {"sha256": target.hashlib.sha256(archive).hexdigest()}}
        build = {"profile": target_doc["profile"], "protocol": 2, "target_test_policy": target_doc, "phase_b_policy": policy}
        release_raw, release_sig, policy_raw, policy_sig, build_raw, build_sig = self.signatures(release, policy, build)
        boot = decode((self.root / ".a5-native-fixture.json").read_bytes())["boot"]
        put(self.root / ".phase-b-device.json", canonical({"fixture": True, "camera_id": "A1B2C3D4", "boot": boot, "architecture": "aarch64"}), 0o600)
        now = int(time.time()); operator = {"schema":1,"phase":"B-adapter-acceptance","profile":policy["profile"],"camera_id":"A1B2C3D4","policy_sha256":target.hashlib.sha256(policy_raw).hexdigest(),"boot":boot,"nonce":nonce,"issued_at":now,"expires_at":now+10,"operator_confirmed":True}
        docs = {"target.py":(ROOT / "workbench/phase_b_target.py").read_bytes(),"release.json":release_raw,"release.json.sig":b"\0"*64 if corrupt else release_sig,"phase-b-preview.json":policy_raw,"phase-b-preview.json.sig":policy_sig,"build.json":build_raw,"build.json.sig":build_sig,"sdk-example-preview-marker-0.1.0.tar.gz":archive,"sdk-example-preview-marker-0.1.0.tar.gz.sig":marker_sig,"operator.json":canonical(operator)}
        docs["request.json"] = canonical({"schema":1,"duration":10,"operator":operator,"files":{n:{"sha256":target.hashlib.sha256(v).hexdigest(),"bytes":len(v)} for n,v in docs.items()}})
        stage=self.root/"run/a5-2x"/(target.STAGE_PREFIX+nonce);stage.mkdir(parents=True,mode=0o700)
        for name,raw in docs.items(): put(stage/name,raw,0o600)
        return stage,io.StringIO(command)

    def test_real_signed_approve_worker_stop_cleanup(self):
        stage,source=self._stage();out=io.StringIO(); before=(self.root/"data/local/a5-2x/foundation/native-adapters.json").read_bytes()
        result=target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)
        rows=[json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([x["event"] for x in rows],["START","STATUS","END"]);self.assertEqual(rows[-1]["reason"],"stop");self.assertTrue(result["clean"])
        self.assertFalse(stage.exists());self.assertFalse((self.root/"run/a5-2x/sdk/preview-session.enabled").exists());self.assertFalse((self.root/"run/a5-2x/sdk/preview-session.sock").exists());self.assertEqual((self.root/"data/local/a5-2x/foundation/native-adapters.json").read_bytes(),before)

    def test_real_signature_replay_fail_closed(self):
        stage,source=self._stage(corrupt=True);out=io.StringIO();self.assertEqual(target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)["status"],"failed")
        stage,source=self._stage(nonce="c"*32);out=io.StringIO();self.assertTrue(target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)["clean"])
        stage,source=self._stage(nonce="c"*32);out=io.StringIO();self.assertEqual(target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)["status"],"failed")

    def rewrite_operator(self,stage,change):
        op=decode((stage/'operator.json').read_bytes());change(op)
        put(stage/'operator.json',canonical(op),0o600)
        request=decode((stage/'request.json').read_bytes());request['operator']=op
        body=(stage/'operator.json').read_bytes();request['files']['operator.json']={'sha256':target.hashlib.sha256(body).hexdigest(),'bytes':len(body)}
        put(stage/'request.json',canonical(request),0o600)

    def test_real_eof_and_expiry_close_without_policy_or_ledger_change(self):
        for reason,command in (('eof',''),('expired','stop\n')):
            with self.subTest(reason=reason):
                stage,source=self._stage(command,nonce=('d' if reason=='eof' else 'e')*32)
                before=target._probe(self.root,True)
                expires=decode((stage/'operator.json').read_bytes())['expires_at']
                result=target.serve(stage,source,io.StringIO(),root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0,
                                    clock=(lambda:expires+1) if reason=='expired' else time.time)
                self.assertEqual(result['reason'],reason);self.assertEqual(result['status'],'closed');self.assertTrue(result['clean'])
                after=target._probe(self.root,True)
                self.assertEqual(after['native_ledger_sha256'],before['native_ledger_sha256'])
                self.assertEqual(after['production_policy_sha256'],before['production_policy_sha256'])
                self.assertFalse(stage.exists())

    def test_actual_approve_rejects_future_expired_and_wrong_identity(self):
        changes=[lambda x:x.update(issued_at=int(time.time())+20,expires_at=int(time.time())+30),
                 lambda x:x.update(issued_at=int(time.time())-20,expires_at=int(time.time())-10),
                 lambda x:x.update(boot='different-boot'),lambda x:x.update(camera_id='00000000'),
                 lambda x:x.update(policy_sha256='0'*64)]
        for number,change in enumerate(changes):
            with self.subTest(number=number):
                stage,source=self._stage(nonce=format(number+1,'032x'));self.rewrite_operator(stage,change);out=io.StringIO()
                result=target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)
                self.assertEqual(result['status'],'failed');self.assertNotIn('START',out.getvalue());self.assertFalse(stage.exists())

    def test_changed_foundation_is_rejected_before_runtime_import(self):
        stage,source=self._stage();file=self.root/'data/local/a5-2x/foundation/preview_session.py'
        file.write_bytes(file.read_bytes()+b'\n# drift\n');out=io.StringIO()
        with patch.object(target,'_runtime_import',side_effect=AssertionError('must not import modified code')) as imports:
            result=target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)
        self.assertEqual(result['status'],'failed');imports.assert_not_called();self.assertNotIn('START',out.getvalue())

    def child(self,stage):
        code="import runpy,sys;from pathlib import Path;t=runpy.run_path(sys.argv[1]);r=t['serve'](Path(sys.argv[1]).parent,sys.stdin,sys.stdout,root=Path(sys.argv[2]),fixture=True,crypto_library=sys.argv[3]);raise SystemExit(0 if r['status']=='closed' else 2)"
        return subprocess.Popen([sys.executable,'-I','-B','-c',code,str(stage/'target.py'),str(self.root),str(CRYPTO)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)

    def test_real_target_events_consumed_by_host_monitor(self):
        import phase_b_controller as host
        stage,_=self._stage();operator=decode((stage/'operator.json').read_bytes());policy=decode((stage/'phase-b-preview.json').read_bytes())
        process=self.child(stage)
        with tempfile.TemporaryFile(mode='w+') as commands:
            commands.write('status\nstop\n');commands.seek(0)
            events=host.monitor(process,operator,policy,deadline_monotonic=time.monotonic()+max(0,operator["expires_at"]-time.time()),commands=commands,show=lambda _:None)
        self.assertEqual(events[0]['event'],'START');self.assertEqual(events[-1]['reason'],'stop');self.assertTrue(events[-1]['clean']);self.assertFalse(stage.exists())

    def test_sigterm_closes_real_isolated_worker_and_staging(self):
        stage,_=self._stage();process=self.child(stage)
        try:
            self.assertTrue(select.select([process.stdout],[],[],10)[0],'helper startup timed out')
            first=json.loads(process.stdout.readline());self.assertEqual(first['event'],'START')
            process.send_signal(signal.SIGTERM)
            output,error=process.communicate(timeout=8)
            end=json.loads(output.splitlines()[-1]);self.assertEqual(end['status'],'failed');self.assertIn('SIGTERM',end['reason']);self.assertTrue(end['clean']);self.assertFalse(stage.exists())
        finally:
            if process.poll() is None:process.kill();process.communicate(timeout=5)

    def test_wall_clock_expiry_with_active_broker_client_and_host_monitor(self):
        import phase_b_controller as host
        stage,_=self._stage()
        issued=int(time.time())-8
        self.rewrite_operator(stage,lambda op:op.update(issued_at=issued,expires_at=issued+10))
        operator=decode((stage/'operator.json').read_bytes());policy=decode((stage/'phase-b-preview.json').read_bytes())
        process=self.child(stage);client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        def ready(message):client.connect(str(self.root/'run/a5-2x/sdk/preview-session.sock'))
        try:
            events=host.monitor(process,operator,policy,deadline_monotonic=time.monotonic()+max(0,operator["expires_at"]-time.time()),show=ready)
            self.assertEqual(events[-1]['reason'],'expired');self.assertEqual(events[-1]['status'],'closed');self.assertFalse(stage.exists())
        finally:client.close()

    def test_real_worker_crash_is_reaped_and_cleanup_has_no_thread_exception(self):
        from preview_session import PreviewTestSession
        stage,source=self._stage();out=io.StringIO();reported=[];stderr=io.StringIO()
        class CrashedSession(PreviewTestSession):
            def start(self):
                state=super().start()
                process=next(iter(self.manager.executors.values())).process
                process.kill()
                time.sleep(.03)  # Intentionally leave this own child unreaped.
                return state
        import contextlib,threading
        with patch.object(threading,'excepthook',side_effect=lambda args:reported.append(args.exc_value)),contextlib.redirect_stderr(stderr):
            result=target.serve(stage,source,out,root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0,session_factory=lambda root,approval:CrashedSession(root,approval,crypto_library=CRYPTO))
        self.assertEqual(result['status'],'failed');self.assertEqual(result['reason'],'worker-unhealthy');self.assertTrue(result['clean'])
        self.assertFalse(reported,reported);self.assertNotIn('PermissionError',stderr.getvalue());self.assertFalse(stage.exists())

    def test_host_clock_skew_both_directions_uses_real_device_authority(self):
        import phase_b_controller as host
        owner=self
        for offset,nonce in ((14,'8'*32),(-14,'9'*32)):
            with self.subTest(host_offset=offset):
                original,_=self._stage(nonce=nonce)
                files={name:(original/name).read_bytes() for name in target.FIXED if name not in ('operator.json','request.json')}
                policy=decode(files['phase-b-preview.json']);verified=host.Candidate(target.VERSION,policy,target.hashlib.sha256(files['phase-b-preview.json']).hexdigest(),files)
                import shutil
                shutil.rmtree(original)
                class Link:
                    def probe(self):return target._probe(owner.root,True)
                    def stage(self,n,rows):
                        self.path=owner.root/'run/a5-2x'/(target.STAGE_PREFIX+n);self.path.mkdir(mode=0o700)
                        for name,body in rows.items():put(self.path/name,body,0o600)
                        return str(self.path)
                    def complete(self,stage,rows):
                        for name,body in rows.items():put(Path(stage)/name,body,0o600)
                    def start(self,stage):return owner.child(Path(stage))
                    def stage_absent(self,stage):return not self.path.exists()
                with tempfile.TemporaryFile(mode='w+') as commands:
                    commands.write('stop\n');commands.seek(0)
                    def monitored(process,operator,selected,**kw):return host.monitor(process,operator,selected,commands=commands,**kw)
                    answers=iter(['A1B2C3D4',host.CONFIRMATION,'A1B2C3D4',host.BACKUP_CONFIRMATION,'10'])
                    with patch.object(host,'verify_candidate',return_value=verified):
                        receipt=host.run_controller('fixture','fixture',prompt=lambda _:next(answers),show=lambda _:None,link_factory=lambda _:Link(),clock=lambda:time.time()+offset,nonce_factory=lambda:nonce,monitor_fn=monitored)
                self.assertEqual(receipt['status'],'closed',receipt);self.assertTrue(receipt['clean'])
                self.assertAlmostEqual(receipt['clock_offset_seconds'],-offset,delta=1)
                self.assertEqual(receipt['device_expires_at']-receipt['device_issued_at'],10)

    def test_helper_holds_maintenance_lock_before_probe_and_runtime_import(self):
        import fcntl
        stage,source=self._stage();realprobe=target._probe;realimport=target._runtime_import;counts={'probe':0,'import':0}
        def locked():
            fd=os.open(self.root/'.transactions/.lifecycle.lock',os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            finally:os.close(fd)
        def checked_probe(root,fixture):
            if counts['probe']==0:locked()
            counts['probe']+=1;return realprobe(root,fixture)
        def checked_import(root):locked();counts['import']+=1;return realimport(root)
        with patch.object(target,'_probe',side_effect=checked_probe),patch.object(target,'_runtime_import',side_effect=checked_import):
            result=target.serve(stage,source,io.StringIO(),root=self.root,fixture=True,crypto_library=CRYPTO,poll_seconds=0)
        self.assertEqual(result['status'],'closed',result);self.assertEqual(counts['import'],1)
        fd=os.open(self.root/'.transactions/.lifecycle.lock',os.O_RDWR)
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        finally:os.close(fd)


if __name__ == "__main__": unittest.main()
