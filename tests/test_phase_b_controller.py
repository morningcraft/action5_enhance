"""Host-only contract tests for the interactive Phase B controller.

These fixtures intentionally use an ephemeral Ed25519 key and a copied marker
archive.  They never instantiate DeviceHost or invoke adb.
"""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
for folder in ("workbench", "tools", "foundation/host", "foundation/sdk"):
    sys.path.insert(0, str(ROOT / folder))

import phase_b_controller as controller
from candidate_policy import TARGET_PROFILE, make_phase_b_policy, make_target_config


MARKER = ROOT / "dist/target-test/Action5-1.1.0-target.3/sdk-example-preview-marker-0.1.0.tar.gz"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def device_info(**changes):
    value = {
        "camera_id": "A1B2C3D4", "profile": TARGET_PROFILE, "architecture": "aarch64",
        "installed": {name: "0.5.2" for name in ("foundation", "a5CLI", "photo-enhance", "devtools-ui")},
        "device_unix_time":1000,"device_monotonic":1000,"ready": True, "boot": "boot-1", "pending": False, "native_registered": 0,
        "native_service_present": False, "preview_present": False,
        "production_policy_sha256": "a" * 64, "native_ledger_sha256": "b" * 64,
        "data_free_bytes": 96 * 1024 * 1024, "data_free_inodes": 1000,
        "run_free_bytes": 1024 * 1024 * 1024, "run_free_inodes": 1000,
    }
    value["installed"]["foundation"]="0.5.3"
    value.update(changes)
    return value


class SignedCandidate(unittest.TestCase):
    """A real signature fixture, separate from the project's signing identity."""
    @classmethod
    def setUpClass(cls):
        if not MARKER.is_file():
            raise unittest.SkipTest("target.3 marker archive is unavailable")
        # /tmp is a symlink on this macOS host; the controller deliberately
        # rejects indirect trust paths, so keep this short-lived fixture below
        # the direct repository root instead.
        cls.temp = tempfile.TemporaryDirectory(prefix=".a5-phase-b-controller-", dir=ROOT)
        cls.base = Path(cls.temp.name)
        cls.private, cls.public = cls.base / "private.pem", cls.base / "public.pem"
        subprocess.run(["node", "-e", "const c=require('crypto'),f=require('fs'),k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600});f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}));", str(cls.private), str(cls.public)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def sign(self, raw):
        source = self.base / ("sign-" + str(time.time_ns()) + ".json")
        signature = source.with_suffix(".sig")
        source.write_bytes(raw)
        subprocess.run(["node", str(ROOT / "tools/sign-capability.mjs"), str(source), str(self.private), str(signature)], check=True, capture_output=True)
        return signature.read_bytes()

    def candidate(self, mutate=None,version=None):
        version=version or controller.VERSION
        folder = self.base / ("candidate-" + str(time.time_ns())); folder.mkdir()
        marker = MARKER.read_bytes()
        target = make_target_config(version, TARGET_PROFILE)
        policy = make_phase_b_policy(version, TARGET_PROFILE, sha(marker))
        public = self.public.read_bytes()
        key_sha = subprocess.run(["node", "-e", "const c=require('crypto'),f=require('fs');process.stdout.write(c.createHash('sha256').update(c.createPublicKey(f.readFileSync(process.argv[1])).export({type:'spki',format:'der'})).digest('hex'))", str(self.public)], check=True, capture_output=True).stdout.decode()
        phase_raw, build_raw = canonical(policy), canonical({"profile": TARGET_PROFILE, "protocol": 2, "target_test_policy": target, "phase_b_policy": policy})
        with io.BytesIO() as output:
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("Action5-Workbench/workbench/phase_b_target.py", (ROOT / "workbench/phase_b_target.py").read_bytes())
                archive.writestr("Action5-Workbench/workbench/phase-b-preview.json", phase_raw)
                archive.writestr("Action5-Workbench/workbench/phase-b-preview.json.sig", self.sign(phase_raw))
                archive.writestr("Action5-Workbench/dist/workbench-acceptance/build.json", build_raw)
                archive.writestr("Action5-Workbench/dist/workbench-acceptance/build.json.sig", self.sign(build_raw))
            workbench = output.getvalue()
        files = {"release-public.pem": public, controller.MARKER: marker,
                 controller.MARKER + ".sig": self.sign(marker),
                 f"Action5-Workbench-{version}-macOS.zip": workbench}
        release = {**target, "workbench": version, "signing": "project-release-ed25519",
                   "phase_b_policy": policy, "public_key_spki_sha256": key_sha,
                   "native_package": {"sha256": sha(marker)},
                   "artifacts": {name: {"bytes": len(raw), "sha256": sha(raw)} for name, raw in files.items()}}
        if mutate:
            mutate(release, files)
        for name, raw in files.items():
            (folder / name).write_bytes(raw)
        raw = canonical(release)
        (folder / "release.json").write_bytes(raw)
        (folder / "release.json.sig").write_bytes(self.sign(raw))
        return folder

    def test_independently_signed_candidate_is_accepted(self):
        for version in ('1.1.0-target.5','1.1.0-target.6'):
            verified=controller.verify_candidate(self.candidate(version=version),self.public)
            self.assertEqual(verified.version,version)
        candidate = controller.verify_candidate(self.candidate(), self.public)
        self.assertEqual(candidate.version, controller.VERSION)
        self.assertEqual(candidate.policy["adapters"], ["preview-frame"])

    def test_signature_inventory_marker_and_policy_variants_fail_closed(self):
        cases = {
            "cohort": lambda release, files: release["phase_b_policy"]["cohort"].update(foundation="0.5.1"),
            "extra-slot": lambda release, files: release["phase_b_policy"].update(adapters=["preview-frame", "jpeg-return"]),
            "marker": lambda release, files: files.__setitem__(controller.MARKER, b"not-the-signed-marker"),
            "bad-artifact": lambda release, files: release["artifacts"].update({"unexpected/path": {"bytes": 0, "sha256": "0" * 64}}),
            "bad-key": lambda release, files: release.update(public_key_spki_sha256="0" * 64),
        }
        for name, mutate in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                controller.verify_candidate(self.candidate(mutate), self.public)


class ControllerStateMachineTests(SignedCandidate):
    def setUp(self):
        self.verified = type("Candidate", (), {"runtime_bytes": controller.RUN_RUNTIME_BYTES, "version": controller.VERSION,
            "policy": make_phase_b_policy(controller.VERSION, TARGET_PROFILE, "c" * 64),
            "policy_sha256": "d" * 64, "files": {"target.py": b"x", controller.MARKER: b"y"}})()

    class Link:
        def __init__(self, readings, on_stage=None):
            self.readings, self.staged, self.completed, self.started = iter(readings), [], [], 0
            self.on_stage = on_stage
        def probe(self):
            value=copy.deepcopy(next(self.readings))
            elapsed=self.clock()-self.started_at if hasattr(self,'clock') else 0
            value['device_unix_time']+=elapsed;value['device_monotonic']+=elapsed
            return value
        def stage(self, nonce, files):
            self.staged.append((nonce, files))
            if self.on_stage: self.on_stage()
            return "/run/a5-2x/phase-b-controller-" + nonce
        def complete(self, stage, files): self.completed.append((stage, files))
        def start(self, stage): self.started += 1; return object()
        def stage_absent(self, stage): return True

    def exercise(self, answers, readings=None, clock=lambda: 1000, monitor=None, on_stage=None):
        self.link = self.Link(readings or [device_info(), device_info(), device_info(), device_info()], on_stage)
        self.link.clock=clock;self.link.started_at=clock()
        values = iter(answers)
        with patch.object(controller, "verify_candidate", return_value=self.verified):
            return controller.run_controller("unused", "unused", prompt=lambda _: next(values), show=lambda _: None,
                link_factory=lambda _: self.link, clock=clock, monotonic=clock, nonce_factory=lambda: "1" * 32,
                monitor_fn=monitor or (lambda *args, **kwargs: [{"event": "END"}]))

    def test_start_is_preceded_by_fresh_checks_and_postcheck_is_clean(self):
        receipt = self.exercise(["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "20"])
        self.assertEqual((receipt["status"], receipt["clean"]), ("closed", True))
        self.assertEqual((len(self.link.staged), len(self.link.completed), self.link.started), (1, 1, 1))
        staged_names = set(self.link.staged[0][1])
        self.assertNotIn("operator.json", staged_names)
        self.assertNotIn("request.json", staged_names)
        self.assertEqual(set(self.link.completed[0][1]), {"operator.json", "request.json"})

    def test_operator_ttl_is_issued_after_slow_immutable_staging(self):
        class Clock:
            value = 1000
            def __call__(self): return self.value
            def advance(self): self.value += 30
        clock = Clock()
        self.exercise(["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "10"],
                      clock=clock, on_stage=clock.advance)
        self.assertEqual(len(self.link.completed), 1)
        operator = json.loads(self.link.completed[0][1]["operator.json"])
        self.assertEqual(operator["issued_at"], 1030)
        self.assertEqual(operator["expires_at"], 1040)
        self.assertEqual(operator["expires_at"] - operator["issued_at"], 10)

    def test_stage_delay_beyond_confirmation_freshness_never_completes_or_starts(self):
        class Clock:
            value = 1000
            def __call__(self): return self.value
            def advance(self): self.value += 200
        clock = Clock()
        receipt = self.exercise(["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "10"],
                                clock=clock, on_stage=clock.advance)
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual((len(self.link.staged), len(self.link.completed), self.link.started), (1, 0, 0))

    def test_interactive_negative_paths_never_stage_or_start(self):
        cases = (["bad"], ["A1B2C3D4", " "], ["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", "NO"],
                 ["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "9"],
                 ["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "301"],
                 ["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "20 "])
        for answers in cases:
            with self.subTest(answers=answers):
                with self.assertRaises((ValueError, StopIteration)): self.exercise(answers)
                self.assertEqual((len(self.link.staged), len(self.link.completed), self.link.started), (0, 0, 0))

    def test_changed_boot_policy_ledger_low_space_and_native_residual_do_not_activate(self):
        unsafe = [
            [device_info(), device_info(boot="boot-2"), device_info(), device_info()],
            [device_info(), device_info(production_policy_sha256="e" * 64), device_info(), device_info()],
            [device_info(), device_info(native_ledger_sha256="e" * 64), device_info(), device_info()],
            [device_info(data_free_bytes=0), device_info(), device_info(), device_info()],
            [device_info(pending=True), device_info(), device_info(), device_info()],
            [device_info(native_service_present=True), device_info(), device_info(), device_info()],
            [device_info(preview_present=True), device_info(), device_info(), device_info()],
        ]
        answers = ["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "20"]
        for readings in unsafe:
            with self.subTest(readings=readings[0]):
                with self.assertRaises(ValueError): self.exercise(answers, readings)
                self.assertEqual((len(self.link.staged), len(self.link.completed), self.link.started), (0, 0, 0))

    def test_prepare_rejects_non_integer_or_out_of_range_duration(self):
        for duration in (True, "20", 9, 301):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                controller.prepare(self.verified, device_info(), duration, "1" * 32, 1)


class MonitorProtocolTests(unittest.TestCase):
    def setUp(self):
        self.operator=dict(type(self).operator,expires_at=int(time.time())+15)

    operator = {"nonce": "1" * 32, "expires_at": int(time.time()) + 15, "policy_sha256": "d" * 64, "boot": "boot-1"}
    policy = {"package": {"archive_sha256": "c" * 64}}

    def process(self, lines, wait_for_stdin=False):
        script = "import json,sys,time\n" + "lines=" + repr(lines) + "\nfor row in lines: print(json.dumps(row),flush=True)\n" + ("line=sys.stdin.readline()\nif line=='stop\\n': print(json.dumps({'event':'END','session':'" + "1" * 32 + "','reason':'stop','status':'closed','clean':True}),flush=True)\n" if wait_for_stdin else "")
        return subprocess.Popen([sys.executable, "-u", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def start(self):
        return {"event": "START", "session": "1" * 32, "expires_at": self.operator["expires_at"], "policy_sha256": "d" * 64, "boot": "boot-1", "marker_sha256": "c" * 64, "status": "running"}

    def test_start_status_end_and_stop_are_accepted(self):
        end = {"event": "END", "session": "1" * 32, "reason": "stop", "status": "closed", "clean": True}
        events = controller.monitor(self.process([self.start(), {"event":"STATUS","session":"1" * 32,"expires_at":self.operator["expires_at"],"status":"running"}, end]), self.operator, self.policy, deadline_monotonic=time.monotonic()+15, show=lambda _: None)
        self.assertEqual(events[-1], end)
        read_fd, write_fd = os.pipe(); controls = os.fdopen(read_fd, "r"); os.write(write_fd, b"stop\n"); os.close(write_fd)
        try:
            events = controller.monitor(self.process([self.start()], True), self.operator, self.policy, deadline_monotonic=time.monotonic()+15, show=lambda _: None, commands=controls)
            self.assertEqual(events[-1]["reason"], "stop")
        finally: controls.close()

    def test_unknown_event_and_disconnect_fail_closed(self):
        for lines, error in (([{"event":"SHELL","session":"1" * 32}], ValueError), ([self.start()], RuntimeError)):
            process = self.process(lines)
            try:
                with self.subTest(lines=lines), self.assertRaises(error):
                    controller.monitor(process, self.operator, self.policy, deadline_monotonic=time.monotonic()+15, show=lambda _: None)
            finally:
                if process.stdin and not process.stdin.closed:
                    try: process.stdin.close()
                    except BrokenPipeError: pass

    def test_broken_pipe_on_fail_closed_still_closes_controller_stdin(self):
        process = self.process([{"event": "SHELL", "session": "1" * 32}])
        with self.assertRaises(ValueError):
            controller.monitor(process, self.operator, self.policy, deadline_monotonic=time.monotonic()+15, show=lambda _: None)
        self.assertTrue(process.stdin.closed)

    def test_expiry_is_a_timeout_and_does_not_become_a_successful_end(self):
        process = self.process([])
        expired = dict(self.operator, expires_at=0)
        try:
            with self.assertRaises(TimeoutError):
                controller.monitor(process, expired, self.policy, deadline_monotonic=0, show=lambda _: None, monotonic=lambda: controller.CLEANUP_GRACE_SECONDS+1)
        finally:
            if process.stdin and not process.stdin.closed:
                try: process.stdin.close()
                except BrokenPipeError: pass


if __name__ == "__main__":
    unittest.main()
