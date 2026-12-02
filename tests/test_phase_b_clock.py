"""Pure-mock Phase B clock contract tests; no adb, keys, or candidates."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workbench"))

import phase_b_controller as controller


def info(*, wall=1014.0, mono=1000.0, **changes):
    result = {
        "camera_id": "A1B2C3D4",
        "profile": "ac204-b4deabe-5.15.123-ab602",
        "architecture": "aarch64",
        "installed": {"foundation": "0.5.3", "a5CLI": "0.5.2", "photo-enhance": "0.5.2", "devtools-ui": "0.5.2"},
        "ready": True,
        "boot": "boot-1",
        "pending": False,
        "native_registered": 0,
        "native_service_present": False,
        "preview_present": False,
        "production_policy_sha256": "a" * 64,
        "native_ledger_sha256": "b" * 64,
        "data_free_bytes": 128 * 1024 * 1024,
        "data_free_inodes": 1000,
        "run_free_bytes": 1024 * 1024 * 1024,
        "run_free_inodes": 1000,
        "device_unix_time": wall,
        "device_monotonic": mono,
    }
    result.update(changes)
    return result


class SequenceClock:
    def __init__(self, values):
        self.values = iter(values)

    def __call__(self):
        return next(self.values)


class ProbeLink:
    def __init__(self, readings):
        self.readings = iter(readings)
        self.staged = []
        self.completed = []
        self.started = 0

    def probe(self):
        return copy.deepcopy(next(self.readings))

    def stage(self, nonce, files):
        self.staged.append((nonce, files))
        return "/run/a5-2x/phase-b-controller-" + nonce

    def complete(self, stage, files):
        self.completed.append((stage, files))

    def start(self, stage):
        self.started += 1
        return object()

    def stage_absent(self, stage):
        return True


class SampleTests(unittest.TestCase):
    def test_sample_accepts_fourteen_second_wall_offset_and_issues_device_time(self):
        for offset in (-14, 14):
            with self.subTest(offset=offset):
                sample = controller.sample_device(ProbeLink([info(wall=1000 + offset)]), SequenceClock([10.0, 10.2]))
                self.assertEqual(sample.issue_time(10.7), int(1000 + offset))

    def test_sample_refuses_missing_bad_or_slow_clock_data(self):
        cases = (
            (info(device_unix_time=None), [1, 1]),
            (info(device_monotonic=float("nan")), [1, 1]),
            (info(device_unix_time=float("inf")), [1, 1]),
            (info(), [1, 6.1]),
        )
        for reading, ticks in cases:
            with self.subTest(reading=reading.get("device_unix_time"), ticks=ticks):
                with self.assertRaises(ValueError):
                    controller.sample_device(ProbeLink([reading]), SequenceClock(ticks))

    def test_sample_issue_refuses_stale_or_reverse_age(self):
        sample = controller.DeviceTimeSample(info(), 10.0, 10.2)
        for now in (10.1, 12.21, float("nan")):
            with self.subTest(now=now), self.assertRaises(ValueError):
                sample.issue_time(now)

    def test_progress_refuses_boot_change_clock_jump_stall_or_backwards(self):
        previous = controller.DeviceTimeSample(info(wall=1000, mono=100), 10.0, 10.1)
        valid = controller.DeviceTimeSample(info(wall=1001, mono=101), 11.0, 11.1)
        controller.check_time_progress(previous, valid)
        cases = (
            controller.DeviceTimeSample(info(boot="boot-2", wall=1001, mono=101), 11, 11.1),
            controller.DeviceTimeSample(info(wall=1009, mono=101), 11, 11.1),
            controller.DeviceTimeSample(info(wall=1005, mono=100), 11, 11.1),
            controller.DeviceTimeSample(info(wall=999, mono=99), 11, 11.1),
        )
        for current in cases:
            with self.subTest(current=current.info):
                with self.assertRaises(ValueError):
                    controller.check_time_progress(previous, current)


class ControllerClockStateTests(unittest.TestCase):
    def _run(self, offset):
        # The stage takes 30 seconds.  Device wall and monotonic clocks advance
        # together, while host audit wall remains deliberately offset-neutral.
        readings = [
            info(wall=1000 + offset, mono=1000),
            info(wall=1000 + offset, mono=1000),
            info(wall=1030 + offset, mono=1030),
            info(wall=1030 + offset, mono=1030),
        ]
        link = ProbeLink(readings)
        verified = type("Candidate", (), {
            "runtime_bytes": controller.RUN_RUNTIME_BYTES,
            "version": controller.VERSION,
            "policy": {"profile": "ac204-b4deabe-5.15.123-ab602", "package": {"archive_sha256": "c" * 64}},
            "policy_sha256": "d" * 64,
            "files": {"target.py": b"x", controller.MARKER: b"y"},
        })()
        observed = {}
        def monitor(*args, **kwargs):
            observed.update(kwargs)
            return [{"event": "END"}]
        # before pair, confirmation, after pair, age, live pair, confirmation,
        # live issue age.  Zero RTT makes each sample conservative and exact.
        monotonic = SequenceClock([100, 100, 100, 100, 100, 100, 100, 130, 130, 130, 130, 130])
        answers = iter(["A1B2C3D4", controller.CONFIRMATION, "A1B2C3D4", controller.BACKUP_CONFIRMATION, "10"])
        with patch.object(controller, "verify_candidate", return_value=verified):
            receipt = controller.run_controller(
                "unused", "unused", prompt=lambda _: next(answers), show=lambda _: None,
                link_factory=lambda _: link, clock=lambda: 1000,
                monotonic=monotonic, nonce_factory=lambda: "1" * 32, monitor_fn=monitor)
        return receipt, link, observed

    def test_device_ahead_or_behind_gets_full_ten_second_lease_after_slow_stage(self):
        for offset in (-14, 14):
            with self.subTest(offset=offset):
                receipt, link, observed = self._run(offset)
                operator = json.loads(link.completed[0][1]["operator.json"])
                self.assertEqual((receipt["status"], receipt["clean"]), ("closed", True))
                self.assertEqual(operator["issued_at"], 1030 + offset)
                self.assertEqual(operator["expires_at"] - operator["issued_at"], 10)
                self.assertEqual(observed["deadline_monotonic"], 140)
                self.assertEqual(link.started, 1)

    def test_missing_or_invalid_device_clock_refuses_before_staging(self):
        for bad in (info(device_unix_time=None), info(device_monotonic=float("nan"))):
            with self.subTest(bad=bad.get("device_unix_time")):
                link = ProbeLink([bad])
                verified = type("Candidate", (), {"runtime_bytes": controller.RUN_RUNTIME_BYTES, "version": controller.VERSION,
                    "policy": {}, "policy_sha256": "d" * 64, "files": {}})()
                with patch.object(controller, "verify_candidate", return_value=verified), self.assertRaises(ValueError):
                    controller.run_controller("unused", "unused", prompt=lambda _: "A1B2C3D4", show=lambda _: None,
                                              link_factory=lambda _: link, monotonic=SequenceClock([1, 1]))
                self.assertEqual(link.staged, [])


class MonitorClockTests(unittest.TestCase):
    def test_monitor_never_reads_host_wall_clock_for_deadline(self):
        operator = {"nonce": "1" * 32, "expires_at": 999, "policy_sha256": "d" * 64, "boot": "boot-1"}
        policy = {"package": {"archive_sha256": "c" * 64}}
        start = {"event": "START", "session": operator["nonce"], "expires_at": 999, "policy_sha256": "d" * 64,
                 "boot": "boot-1", "marker_sha256": "c" * 64, "status": "running"}
        end = {"event": "END", "session": operator["nonce"], "reason": "stop", "status": "closed", "clean": True}
        script = "import json;print(json.dumps(" + repr(start) + "));print(json.dumps(" + repr(end) + "))"
        process = subprocess.Popen([sys.executable, "-u", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with patch.object(controller.time, "time", side_effect=AssertionError("wall clock must not be used")):
            events = controller.monitor(process, operator, policy, deadline_monotonic=10, monotonic=lambda: 0, show=lambda _: None)
        self.assertEqual(events[-1], end)




class CleanupBudgetTests(unittest.TestCase):
    def test_expired_monitor_does_not_start_a_second_cleanup_grace(self):
        import io,subprocess
        class Hung:
            def __init__(self):
                self.stdin=io.BytesIO();self.stdout=io.BytesIO();self.stderr=io.BytesIO();self.waits=[];self.killed=False;self.returncode=None
            def wait(self,timeout):
                self.waits.append(timeout)
                if self.killed:self.returncode=-9;return -9
                raise subprocess.TimeoutExpired('fixture',timeout)
            def terminate(self):pass
            def kill(self):self.killed=True
        process=Hung()
        with self.assertRaises(TimeoutError):
            controller.monitor(process,{'nonce':'a'*32,'expires_at':1000},{},deadline_monotonic=0,monotonic=lambda:controller.CLEANUP_GRACE_SECONDS+1,show=lambda _:None)
        self.assertEqual(process.waits,[0,0,3])
        self.assertTrue(process.killed)

if __name__ == "__main__":
    unittest.main()
