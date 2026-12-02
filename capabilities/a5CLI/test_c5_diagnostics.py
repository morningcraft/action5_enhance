import importlib.util
from contextlib import ExitStack
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import time
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("c5_diagnostics", Path(__file__).with_name("c5_diagnostics.py"))
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)
ORIGINAL_BOOT_WANTS = diagnostics.boot_wants_watch


class DiagnosticsTests(unittest.TestCase):
    def test_event_summary_never_exports_context_or_identifiers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "boot-private-id-events.0.jsonl").write_text(
                json.dumps({"event": "native_state_change", "bootid": "private-id", "pid": 99,
                            "drop_count": 2, "reason": "private"}) + "\n" +
                json.dumps({"event": "display_power", "bootid": "private-id", "pid": 99, "drop_count": 2}) + "\n")
            (root / "boot-private-id-context.0.jsonl").write_text(
                json.dumps({"native_logs": {"x": {"tail_b64": "SECRET"}}}) + "\n")
            with patch.object(diagnostics, "POWER_DIR", root):
                summary = diagnostics.power_events()
            encoded = json.dumps(summary)
            self.assertEqual(summary["events"], {"power": 1, "state": 1, "gui": 0, "other": 0})
            self.assertEqual(summary["reported_drops"], 2)
            self.assertNotIn("private-id", encoded)
            self.assertNotIn("SECRET", encoded)
            self.assertNotIn("tail_b64", encoded)


class RuntimeDiagnosticsTests(unittest.TestCase):
    now = 100_000_000_000

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.base, self.run, self.proc, self.power = (root / name for name in ("base", "run", "proc", "power"))
        for directory in (self.base, self.run, self.proc, self.power):
            directory.mkdir()
        self.boot_id_file = self.proc / "boot-id"
        self.boot_id_file.write_text("secret-boot-id\n")
        paths = {"BASE": self.base, "RUN": self.run, "POWER_DIR": self.power,
                 "PROC": self.proc, "PROC_STAT": self.proc / "stat", "BOOT_ID": self.boot_id_file,
                 "MS_SETTINGS": self.base / "ms_setting.json", "RELEASE": self.base / "open-release.json",
                 "POWER_SUPPLY": root / "supply", "THERMAL": root / "thermal", "CPUFREQ": root / "cpufreq"}
        for name, path in paths.items():
            stack.enter_context(patch.object(diagnostics, name, path))
        stack.enter_context(patch.object(diagnostics.time, "monotonic_ns", return_value=self.now))
        self.unit = stack.enter_context(patch.object(diagnostics, "unit_state",
                                                    side_effect=lambda command, name, states:
                                                    "active" if command == "is-active" else "enabled"))
        self.boot_wants = stack.enter_context(patch.object(diagnostics, "boot_wants_watch", return_value=True))

    def record(self, name, value):
        (self.run / (name + ".json")).write_text(json.dumps(value))

    def sysfs_values(self, directory, **values):
        directory.mkdir(parents=True, exist_ok=True)
        for name, value in values.items():
            (directory / name).write_text(f"{value}\n")

    def camera(self, **changes):
        record = {"mode": 5, "rc": [0, 0, 0, 0], "picture_format": [0, 0, 4], "storage": 1,
                  "eligible": True, "photo_features": 0x3f, "lut_supported": True,
                  "video": {"valid": True, "recording": 0}}
        record.update(changes)
        self.record("camera-status", record)

    def preview(self, **changes):
        record = {"monotonic_ns": self.now - 1_000_000_000, "mode": 2, "lut_id": 11, "strength": 40,
                  "processed": 100, "processed_fps": 29.97, "detail_roi_frames": 50,
                  "resource_pending": False, "error": "private preview error"}
        record.update(changes)
        self.record("liveview-status", record)

    def installed_camera(self):
        (self.base / "installed.enabled").touch()
        for name in ("enabled", "metadata-enabled"):
            (self.run / name).touch()
        (self.base / "photo-lut.setting").write_text("11 40\n")
        (self.run / "photo-lut.active").write_text("11 40\n")
        (self.run / "photo-lut.format").write_text("1\n")
        (self.run / "eligible").write_text("1\n")
        (self.run / "photo-crop.supported").write_text("2\n")
        (self.run / "zoom").write_text("1\n")
        self.record("boot-state", {"enabled": True, "reason": "private boot details"})
        self.record("camera-launch", {"status": "ready", "boot_id": "secret-boot-id",
                                      "realtime_ns": time.time_ns() - 1_000_000_000,
                                      "launch_pid": "301", "launch_start_ticks": "70",
                                      "qmmf": {"pid": "302", "start_ticks": "71"}})
        for pid, ticks in ((301, 70), (302, 71)):
            directory = self.proc / str(pid)
            directory.mkdir()
            (directory / "stat").write_text(f"{pid} (long name (w) spaces) S" + " 0" * 18 + f" {ticks} 0\n")
        self.record("lut-resource-status", {"id": 11, "available": True, "name": "private LUT name"})
        self.camera()
        self.preview()

    def test_ready_photo_and_effective_scope_crop(self):
        self.installed_camera()
        (self.run / "photo-aspect").write_text("w\n")
        self.record("lut-scan-result", {"state": "ready", "visible_count": 19, "invalid_count": 2,
                                        "generation": 4, "errors": ["private filenames"]})
        report = diagnostics.snapshot()
        self.assertEqual(report["schema"], "a5-c5-diagnostics/v1")
        self.assertEqual(report["camera"]["picture_format"], {"ratio": 0, "fov": 0, "size": 4})
        self.assertEqual(report["camera"]["picture_format_name"], "L (4:3)")
        self.assertEqual(report["camera"]["storage_format"], "JPEG")
        self.assertTrue(report["installation"]["ready"])
        self.assertTrue(report["installation"]["boot_enabled"])
        self.assertTrue(report["installation"]["installed"])
        self.assertEqual(report["photo"]["crop"], "2.39:1")
        self.assertEqual(report["photo"]["zoom"], 1)
        self.assertEqual(report["photo"]["configured_lut"], {"state": "configured", "id": 11, "strength": 40})
        self.assertEqual(report["photo"]["guard_lut"], {"state": "active", "id": 11, "strength": 40})
        self.assertEqual(report["preview"]["state"], "fresh")
        self.assertEqual(report["preview"]["lut"], {"state": "applied", "id": 11, "strength": 40})
        self.assertEqual(report["catalog"], {"state": "ready", "visible_count": 19, "invalid_count": 2, "generation": 4})
        encoded = json.dumps(report)
        self.assertLess(len(encoded), 65536)
        self.assertNotIn("private", encoded)
        self.assertNotIn("secret-boot-id", encoded)

    def test_selected_zoom_is_overridden_by_crop_and_feature_gates(self):
        self.installed_camera()
        (self.run / "zoom").write_text("2\n")
        self.assertEqual(diagnostics.snapshot()["photo"]["zoom"], 2)
        (self.run / "photo-aspect").write_text("s\n")
        photo = diagnostics.snapshot()["photo"]
        self.assertEqual((photo["selected_zoom"], photo["zoom"], photo["crop"]), (2, 1, "1:1"))
        self.camera(photo_features=0x3f & ~(diagnostics.PHOTO_ZOOM | diagnostics.PHOTO_CROP))
        photo = diagnostics.snapshot()["photo"]
        self.assertEqual((photo["selected_zoom"], photo["zoom"], photo["crop"]), (2, 1, "native"))
        self.camera(eligible=False, picture_format=[1, 0, 3], storage=2)
        (self.run / "eligible").write_text("0\n")
        report = diagnostics.snapshot()
        self.assertEqual(report["camera"]["picture_format_name"], "M (16:9)")
        self.assertEqual(report["camera"]["storage_format"], "JPEG+RAW")
        self.assertEqual(report["photo"]["crop"], "native")
        self.assertEqual(report["photo"]["zoom"], 1)

    def test_guard_gated_preview_off_fallback_stale_or_without_frame(self):
        self.installed_camera()
        (self.run / "photo-lut.error").write_text("private filename")
        report = diagnostics.snapshot()
        self.assertEqual(report["photo"]["configured_lut"]["id"], 11)
        self.assertEqual(report["photo"]["guard_lut"]["state"], "gated")
        self.assertIn("photo_lut_error", report["errors"])
        self.assertNotIn("private filename", json.dumps(report))
        self.preview(resource_pending=True, lut_id=0, strength=0)
        self.assertEqual(diagnostics.snapshot()["preview"]["lut"]["state"], "fallback")
        self.preview(lut_id=0, strength=40)
        self.assertEqual(diagnostics.snapshot()["preview"]["lut"], {"state": "off", "id": 0, "strength": 40})
        self.preview(monotonic_ns=self.now - 5_000_000_000)
        preview = diagnostics.snapshot()["preview"]
        self.assertEqual(preview["age_ms"], 5000)
        self.assertEqual(preview["lut"], {"state": "stale", "id": None, "strength": None})
        self.preview(processed_fps=0)
        self.assertEqual(diagnostics.snapshot()["preview"]["lut"]["state"], "unknown")
        self.preview(monotonic_ns=self.now + 1)
        self.assertEqual(diagnostics.snapshot()["preview"]["state"], "unavailable")

    def test_missing_and_failed_sdk_do_not_report_stock_fields_as_valid(self):
        missing = diagnostics.snapshot()
        self.assertIsNone(missing["camera"]["mode"])
        self.assertIsNone(missing["photo"]["zoom"])
        self.assertEqual(missing["photo"]["configured_lut"]["state"], "unknown")
        self.assertEqual(missing["preview"]["state"], "unavailable")
        self.installed_camera()
        self.camera(rc=[0, -1015, -1015, -1015])
        report = diagnostics.snapshot()
        self.assertFalse(report["camera"]["sdk_ready"])
        self.assertFalse(report["installation"]["ready"])
        self.assertTrue(report["installation"]["installed"])
        self.assertTrue(report["installation"]["boot_enabled"])
        self.assertIsNone(report["camera"]["picture_format"])
        self.assertIsNone(report["camera"]["storage_format"])
        self.camera(mode=1, rc=[0, -1015, -1015, -1], eligible=False)
        report = diagnostics.snapshot()
        self.assertTrue(report["camera"]["sdk_ready"])
        self.assertEqual(report["photo"]["guard_lut"]["state"], "inapplicable")
        self.assertIsNone(report["photo"]["zoom"])
        self.assertIsNone(report["preview"]["camera_mode"])
        (self.proc / "301" / "stat").write_text("301 (new generation) S" + " 0" * 18 + " 72 0\n")
        self.assertFalse(diagnostics.snapshot()["installation"]["ready"])

    def test_sample_collects_only_bounded_runtime_counters(self):
        self.preview(front_mirror={"cloned": 42, "private": "keep private"})
        self.record("consumer-gate-status", {"updated_monotonic_ns": self.now - 50_000_000,
                                             "lcd_replaced": 77, "pid": 99, "old_camera_path": "private path"})
        self.record("video-lut-status", {"frames": 5, "pid": 99, "proxy_preview_frames": 4})
        (self.proc / "stat").write_text("cpu  1 2 3 4 5 6 7 8 9 10\n" + "more lines\n" * 100)
        with patch.object(diagnostics, "service_summary", side_effect=AssertionError("unexpected service probe")), \
                patch.object(diagnostics, "power_events", side_effect=AssertionError("unexpected event scan")):
            point = diagnostics.measurement(time.monotonic())
        self.assertEqual(point["observed_monotonic_ns"], self.now)
        self.assertEqual(point["runtime"]["liveview-status"]["detail_roi_frames"], 50)
        self.assertEqual(point["runtime"]["liveview-status"]["front_mirror"], {"cloned": 42})
        self.assertEqual(point["runtime"]["consumer-gate-status"]["lcd_replaced"], 77)
        self.assertEqual(point["runtime"]["video-lut-status"]["proxy_preview_frames"], 4)
        self.assertIn("file_age_ms", point["runtime"]["video-lut-status"])
        self.assertEqual(point["counters"]["cpu_jiffies"], list(range(1, 11)))
        self.assertNotIn("private", json.dumps(point))
        self.assertNotIn('"pid"', json.dumps(point))

    def test_snapshot_and_sample_report_policy_frequencies_and_supply_estimates(self):
        self.sysfs_values(diagnostics.CPUFREQ / "policy0", scaling_cur_freq=1804800, scaling_max_freq=2016000)
        self.sysfs_values(diagnostics.CPUFREQ / "policy3", scaling_cur_freq=2803200)
        self.sysfs_values(diagnostics.CPUFREQ / "policy5", scaling_cur_freq=2500000)
        self.sysfs_values(diagnostics.CPUFREQ / "policy7", scaling_cur_freq=0, scaling_max_freq="unreadable")
        self.sysfs_values(diagnostics.POWER_SUPPLY / "usb", online=1, voltage_now=5102000,
                          current_now=325000, input_current_limit=3000000)
        self.sysfs_values(diagnostics.POWER_SUPPLY / "battery", present=1, voltage_now=4409000,
                          current_now=-500000, power_now=12345)
        for report in (diagnostics.snapshot(), diagnostics.measurement(time.monotonic())):
            self.assertEqual(report["counters"]["cpu_frequency_khz"], {
                "policy0": {"cpus": [0, 1, 2], "current": 1804800, "max": 2016000},
                "policy3": {"cpus": [3, 4, 5, 6], "current": 2803200, "max": None},
                "policy7": {"cpus": [7], "current": None, "max": None},
            })
            self.assertEqual(report["power_supply"]["usb"]["input_current_limit"], 3000000)
            self.assertEqual(report["power_supply"]["battery"]["current_now"], -500000)
            self.assertNotIn("power_now", report["power_supply"]["battery"])
            self.assertEqual(report["power_estimates_mw"], {"usb_input": 1658.15, "battery_terminal_signed": -2204.5})

    def test_unavailable_estimates_and_reported_zero_are_distinct(self):
        self.sysfs_values(diagnostics.POWER_SUPPLY / "usb", online=0, voltage_now=5102000, current_now=325000)
        self.sysfs_values(diagnostics.POWER_SUPPLY / "battery", present=1, voltage_now=4409000, current_now=0)
        estimates = diagnostics.measurement(time.monotonic())["power_estimates_mw"]
        self.assertEqual(estimates, {"usb_input": None, "battery_terminal_signed": 0})
        self.sysfs_values(diagnostics.POWER_SUPPLY / "usb", online=1, current_now=-1)
        self.sysfs_values(diagnostics.POWER_SUPPLY / "battery", voltage_now="unreadable")
        estimates = diagnostics.measurement(time.monotonic())["power_estimates_mw"]
        self.assertEqual(estimates, {"usb_input": None, "battery_terminal_signed": None})

    def test_timeline_is_bounded_and_current_boot_only(self):
        records = [{"event": "native_state_change", "bootid": "secret-boot-id", "pid": 99,
                    "monotonic_ns": value, "detail": "private"} for value in range(1, 20)]
        records.append({"event": "display_power", "bootid": "older-boot", "monotonic_ns": 30})
        (self.power / "boot-private-events.0.jsonl").write_text("\n".join(map(json.dumps, records)) + "\n")
        summary = diagnostics.power_events()
        self.assertEqual(summary["events"]["power"], 1)
        self.assertEqual(len(summary["recent"]), 12)
        self.assertEqual(summary["recent"][-1], {"monotonic_ns": 19, "class": "state"})
        self.assertNotIn("private", json.dumps(summary))

    def test_reads_reject_symlink_and_oversized_record(self):
        record = self.base / "oversized"
        record.write_text('{"small": true}' + ' ' * 32)
        self.assertEqual(diagnostics.json_object(record, 20), {})
        link = self.base / "link"
        os.symlink(record, link)
        self.assertIsNone(diagnostics.read_limited(link))

    def test_boot_dependency_can_be_enabled_when_unit_reports_disabled(self):
        self.installed_camera()
        self.unit.side_effect = lambda command, name, states: "active" if command == "is-active" else "disabled"
        self.boot_wants.side_effect = ORIGINAL_BOOT_WANTS
        with patch.object(diagnostics.subprocess, "run", return_value=CompletedProcess(
                [], 0, "Wants=network.target a5-power-trace.service a5-2x-watch.service\n")):
            installation = diagnostics.snapshot()["installation"]
        self.assertTrue(installation["installed"])
        self.assertTrue(installation["boot_enabled"])
        self.assertEqual(installation["watch_enable_state"], "disabled")


if __name__ == "__main__":
    unittest.main()
