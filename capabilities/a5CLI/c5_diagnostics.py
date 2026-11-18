#!/usr/bin/env python3
"""Read-only, privacy-bounded Action 5 diagnostics.

Usage: c5_diagnostics.py [snapshot|sample SECONDS]

This tool never creates files or calls camera APIs.  It intentionally does not
export power-trace context records: those can contain OEM log tails and encoded
bytes. It reads only a bounded tail of event JSONL records and publishes
aggregate counts and recent event classes for the current boot.
"""
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path


BASE = Path("/data/local/a5-2x")
POWER_DIR = BASE / "diagnostics/power"
MS_SETTINGS = Path("/data/ms_setting.json")
RELEASE = BASE / "open-release.json"
RUN = Path("/run/a5-2x")
PROC = Path("/proc")
PROC_STAT = PROC / "stat"
BOOT_ID = PROC / "sys/kernel/random/boot_id"
POWER_SUPPLY = Path("/sys/class/power_supply")
THERMAL = Path("/sys/class/thermal")
CPUFREQ = Path("/sys/devices/system/cpu/cpufreq")
CPU_POLICIES = {"policy0": (0, 1, 2), "policy3": (3, 4, 5, 6), "policy7": (7,)}
SERVICES = ("dji_camera3", "qmmf-server", "gui", "sub_gui", "a5-2x-watch", "a5-power-trace")
PHOTO_LUT, PHOTO_ZOOM, PHOTO_CROP = 1, 8, 16
PHOTO_MODE = 5
PHOTO_FORMAT_NAMES = {(0, 0, 4): "L (4:3)", (0, 0, 3): "M (4:3)",
                      (1, 0, 3): "M (16:9)", (1, 0, 4): "L (16:9)"}
STORAGE_FORMATS = {1: "JPEG", 2: "JPEG+RAW"}
# The liveview hook publishes approximately every two seconds while fed.
PREVIEW_FRESH_NS = 4_000_000_000
RUNTIME_FIELDS = {
    "boot-state": ("enabled", "encoder_warmup_ms", "encoder_warmup_rc", "font_diagnostics"),
    "camera-status": ("mode", "eligible", "photo_features", "lut_supported"),
    "liveview-status": ("monotonic_ns", "mode", "source_fps", "processed_fps", "calls", "linear_frames",
                        "processed", "errors", "shared_main_frames", "detail_roi_frames", "detail_1x_frames",
                        "mean_us", "max_us", "ab24_frames", "ab24_fallbacks", "resource_failures",
                        "resource_identity_frames", "resource_pending"),
    "consumer-gate-status": ("updated_monotonic_ns", "display_calls", "lcd_replaced", "lcd_dropped",
                             "remote_forwarded", "remote_dropped", "front_hits", "rear_hits", "suppressed",
                             "gating_enabled", "preview_visible", "symbols_ready", "processor"),
    "video-lut-status": ("frames", "failures", "math_us", "dp_native_dropped", "record_capture",
                         "main_preview_frames", "main_preview_failures", "proxy_preview_frames",
                         "proxy_preview_failures"),
    "power-trace.status": ("received", "invalid"),
}
THERMAL_ZONES = {31: "cpuss-0", 32: "cpuss-1", 33: "cpuss-2", 34: "cpuss-3", 55: "ddr",
                 63: "gpuss-0", 90: "skin-msm-therm", 101: "battery"}
EVENT_MAX_FILES = 4
EVENT_MAX_BYTES_PER_FILE = 128 * 1024
EVENT_MAX_LINES_PER_FILE = 2048
SAFE_EVENT_CLASSES = {
    "native_power": "power", "power": "power", "power_state": "power",
    "display_state": "power", "display_power": "power",
    "native_state_change": "state",
    "gui_log": "gui", "gui_state": "gui", "state": "gui", "log": "gui", "refresh_ui": "gui",
}
SAFE_SYMBOLS = {"Unknown", "Charging", "Discharging", "Full", "Not charging", "Good", "Cold", "Dead", "Overheat", "Over voltage", "Unspecified failure"}


def read_regular(path, limit, *, prefix=False):
    """Read a bounded regular file and its modification time from the same fd."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode):
                return None, None
            raw = source.read(limit if prefix else limit + 1)
            if len(raw) > limit:
                return None, None
            return raw.decode("utf-8", "replace"), info.st_mtime_ns
    except OSError:
        return None, None


def read_limited(path, limit=4096, *, prefix=False):
    raw, _ = read_regular(path, limit, prefix=prefix)
    return raw.strip() if raw is not None else None


def integer_file(path):
    value = read_limited(path, 128)
    return int(value) if value is not None and re.fullmatch(r"-?[0-9]+", value) else None


def json_record(path, limit=8192):
    raw, modified = read_regular(path, limit)
    try:
        value = json.loads(raw) if raw else None
    except (ValueError, RecursionError):
        value = None
    return (value, modified) if isinstance(value, dict) else ({}, None)


def json_object(path, limit=8192):
    return json_record(path, limit)[0]


def numeric_fields(value, keys):
    return {key: value[key] for key in keys if key in value and type(value[key]) in (int, bool, float)
            and -10**20 < value[key] < 10**20}


def runtime_records(names):
    return {name: json_record(RUN / (name + ".json")) for name in names}


def runtime_counters(records, realtime_ns):
    result = {}
    for name, (record, modified) in records.items():
        if name not in RUNTIME_FIELDS:
            continue
        result[name] = numeric_fields(record, RUNTIME_FIELDS[name])
        if name == "video-lut-status" and modified is not None and modified <= realtime_ns:
            # This producer has no monotonic timestamp. Give the age of the
            # observed file so callers can spot repeated old counters.
            result[name]["file_age_ms"] = (realtime_ns - modified) // 1_000_000
    mirror = records.get("liveview-status", ({}, None))[0].get("front_mirror")
    if isinstance(mirror, dict):
        result["liveview-status"]["front_mirror"] = numeric_fields(
            mirror, ("cloned", "paired_consumed", "failures", "dispatches"))
    return result


def runtime_summary(records, realtime_ns):
    result = {"settings": numeric_fields(json_object(MS_SETTINGS, 64 * 1024),
                                        ("current_work_mode", "current_stream_source_type"))}
    version = json_object(RELEASE).get("version")
    if isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.-]{1,29})?", version):
        result["version"] = version
    result.update(runtime_counters(records, realtime_ns))
    return result


def bounded_int(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def boolean(value):
    return value if type(value) is bool else None


def marker(path):
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except FileNotFoundError:
        return False
    except OSError:
        return None


def camera_summary(record):
    raw_rc = record.get("rc")
    sdk_rc = None
    if isinstance(raw_rc, list) and len(raw_rc) == 4:
        values = [bounded_int(value, -2**31, 2**31 - 1) for value in raw_rc]
        if None not in values:
            sdk_rc = values
    mode = bounded_int(record.get("mode"), 0, 2**31 - 2) if sdk_rc and sdk_rc[0] == 0 else None
    ready = (mode is not None and (mode != PHOTO_MODE or sdk_rc[1:3] == [0, 0])) if sdk_rc else None
    raw_format = record.get("picture_format")
    picture = None
    storage = None
    if mode == PHOTO_MODE:
        if sdk_rc[1] == 0 and isinstance(raw_format, list) and len(raw_format) == 3:
            fields = tuple(bounded_int(value, 0, 2**32 - 1) for value in raw_format)
            if None not in fields:
                picture = dict(zip(("ratio", "fov", "size"), fields))
        if sdk_rc[2] == 0:
            storage = bounded_int(record.get("storage"), 0, 2**31 - 1)
    video = record.get("video")
    recording = None
    if mode is not None and isinstance(video, dict) and video.get("valid") is True:
        record_value = bounded_int(video.get("recording"), 0, 1)
        if record_value is not None:
            recording = bool(record_value)
    return {"mode": mode, "sdk_rc": sdk_rc, "sdk_ready": ready,
            "picture_format": picture,
            "picture_format_name": PHOTO_FORMAT_NAMES.get(tuple(picture.values())) if picture else None,
            "storage_code": storage, "storage_format": STORAGE_FORMATS.get(storage),
            "recording": recording, "eligible": boolean(record.get("eligible")),
            "photo_features": bounded_int(record.get("photo_features"), 0, 0x3f),
            "lut_supported": boolean(record.get("lut_supported"))}


def lut_setting(path):
    raw = read_limited(path, 63)
    if raw is None or not re.fullmatch(r"[0-9]{1,10}[ \t]+[0-9]{1,3}", raw):
        return None, None
    lut_id, strength = map(int, raw.split())
    return (lut_id, strength) if lut_id <= 2**32 - 1 and strength in range(0, 101, 10) else (None, None)


def lut_summary(state, lut_id=None, strength=None):
    return {"state": state, "id": lut_id, "strength": strength}


def photo_geometry(camera, enabled):
    features = camera["photo_features"]
    selected_zoom = bounded_int(integer_file(RUN / "zoom"), 1, 2)
    crop_support = bounded_int(integer_file(RUN / "photo-crop.supported"), 0, 2)
    crop = None
    zoom = None
    if camera["mode"] == PHOTO_MODE and camera["sdk_ready"] is True and features is not None:
        eligible_file = bounded_int(integer_file(RUN / "eligible"), 0, 1)
        # These atoms and SDK status are published separately. A mismatch
        # can be a mode or format change in progress.
        eligible = (bool(eligible_file) if eligible_file is not None and
                    bool(eligible_file) is camera["eligible"] else None)
        metadata = marker(RUN / "metadata-enabled")
        if (enabled is False or eligible is False or not features & PHOTO_CROP or
                metadata is False or crop_support in (0, 1)):
            crop = "native"
        elif all((enabled, eligible, metadata)) and crop_support == 2:
            raw, _ = read_regular(RUN / "photo-aspect", 2)
            if raw in ("s\n", "w\n"):
                crop = {"s\n": "1:1", "w\n": "2.39:1"}[raw]
            elif marker(RUN / "photo-aspect") is False:
                crop = "native"
        if (enabled is False or eligible is False or not features & PHOTO_ZOOM or
                crop in ("1:1", "2.39:1")):
            zoom = 1
        elif enabled and eligible and crop == "native":
            zoom = selected_zoom
    return {"zoom": zoom, "selected_zoom": selected_zoom, "crop": crop, "crop_support": crop_support}


def photo_summary(camera, enabled, records, errors):
    configured_id, configured_strength = lut_setting(BASE / "photo-lut.setting")
    guard_id, guard_strength = lut_setting(RUN / "photo-lut.active")
    photo_format = bounded_int(integer_file(RUN / "photo-lut.format"), 0, 4)
    features = camera["photo_features"]
    configured = lut_summary("unknown" if configured_id is None else
                             "off" if configured_id == 0 else "configured", configured_id, configured_strength)
    state = lut_summary("unknown")
    if camera["mode"] is not None and camera["mode"] != PHOTO_MODE:
        state = lut_summary("inapplicable")
    elif enabled is False or features is not None and not features & PHOTO_LUT or "photo_lut_error" in errors:
        state = lut_summary("gated")
    elif camera["sdk_ready"] is True and photo_format is not None:
        if photo_format == 0 and camera["lut_supported"] is False:
            state = lut_summary("gated")
        elif photo_format > 0 and camera["lut_supported"] is True and guard_id is not None:
            resource = records["lut-resource-status"][0]
            if "lut_resource_unavailable" in errors:
                state = lut_summary("gated")
            elif guard_id == 0 or (resource.get("available") is True and
                                   bounded_int(resource.get("id"), 1, 2**32 - 1) == guard_id):
                state = lut_summary("off" if guard_id == 0 else "active", guard_id, guard_strength)
    return {"configured_lut": configured, "guard_lut": state, "guard_format_code": photo_format,
            **photo_geometry(camera, enabled)}


def preview_summary(records, now_ns, camera, errors):
    preview, modified = records["liveview-status"]
    _, camera_modified = records["camera-status"]
    published = bounded_int(preview.get("monotonic_ns"), 1, 2**63 - 1)
    age_ns = now_ns - published if published is not None and published <= now_ns else None
    state = "unavailable" if age_ns is None else "fresh" if age_ns <= PREVIEW_FRESH_NS else "stale"
    lut = lut_summary("unknown" if state == "fresh" else state)
    camera_mode = camera["mode"] if camera_modified is not None and modified is not None and modified >= camera_modified else None
    if state == "fresh" and camera_mode is not None:
        lut_id = bounded_int(preview.get("lut_id"), 0, 2**32 - 1)
        strength = bounded_int(preview.get("strength"), 0, 100)
        processed = bounded_int(preview.get("processed"), 1, 2**63 - 1)
        rate = numeric_fields(preview, ("processed_fps",)).get("processed_fps")
        # Producer lut_id can be set before rendering. Require processed
        # frames in the measured interval and a healthy grade path.
        if (processed and type(rate) in (int, float) and rate > 0 and lut_id is not None and
                strength is not None and strength % 10 == 0):
            if "liveview_error" in errors:
                lut = lut_summary("gated")
            elif preview.get("resource_pending") is True and lut_id == 0:
                lut = lut_summary("fallback", 0, 0)
            elif lut_id == 0:
                lut = lut_summary("off", 0, strength)
            elif preview.get("mode") == 2 and preview.get("resource_pending") is False:
                lut = lut_summary("applied" if strength else "identity", lut_id, strength)
    return {"state": state, "age_ms": age_ns // 1_000_000 if age_ns is not None else None,
            "camera_mode": camera_mode if state == "fresh" else None, "lut": lut}


def catalog_summary():
    # Scan receipts can include hundreds of errors with filenames. Only
    # export the scanner's state and numeric counts, never those messages.
    record = json_object(RUN / "lut-scan-result.json", 512 * 1024)
    state = record.get("state")
    if state not in ("ready", "error", "deferred"):
        return {"state": "unavailable", "visible_count": None, "invalid_count": None, "generation": None}
    return {"state": state, "visible_count": bounded_int(record.get("visible_count"), 0, 100),
            "invalid_count": bounded_int(record.get("invalid_count"), 0, 2**31 - 1),
            "generation": bounded_int(record.get("generation"), 0, 2**64 - 1)}


def power_supply_summary():
    result = {"battery": {}, "usb": {}}
    # These are documented POWER_SUPPLY properties, not arbitrary uevent text.
    fields = {
        "battery": ("capacity", "temp", "voltage_now", "current_now", "charge_counter", "present"),
        "usb": ("online", "voltage_now", "current_now", "current_max", "input_current_limit"),
    }
    for supply, names in fields.items():
        root = POWER_SUPPLY / supply
        for name in names:
            value = integer_file(root / name)
            if value is not None:
                result[supply][name] = value
        for name in ("status", "health"):
            value = read_limited(root / name, 128)
            if value in SAFE_SYMBOLS:
                result[supply][name] = value
    return result


def supply_power_mw(supply, active_field, minimum_current):
    if supply.get(active_field) != 1:
        return None
    voltage = bounded_int(supply.get("voltage_now"), 1, 2**31 - 1)
    current = bounded_int(supply.get("current_now"), minimum_current, 2**31 - 1)
    if voltage is None or current is None:
        return None
    return round(voltage * current / 1_000_000_000, 3)


def power_telemetry():
    supplies = power_supply_summary()
    # Kernel voltage/current use micro-units. Battery current is signed net flow.
    return {"power_supply": supplies, "power_estimates_mw": {
        "usb_input": supply_power_mw(supplies["usb"], "online", 0),
        "battery_terminal_signed": supply_power_mw(supplies["battery"], "present", -2**31),
    }}


def cpu_and_thermal():
    cpu = []
    cpu_line = read_limited(PROC_STAT, 1024, prefix=True)
    if cpu_line:
        first = cpu_line.splitlines()[0].split()
        if first and first[0] == "cpu":
            cpu = [int(item) for item in first[1:11] if item.isdigit()]
    temperatures = {}
    for zone, name in THERMAL_ZONES.items():
        directory = THERMAL / ("thermal_zone%d" % zone)
        if read_limited(directory / "type", 128) == name:
            value = integer_file(directory / "temp")
            if value is not None:
                temperatures[name] = value
    frequencies = {}
    for policy, cpus in CPU_POLICIES.items():
        directory = CPUFREQ / policy
        frequencies[policy] = {
            "cpus": list(cpus),
            "current": bounded_int(integer_file(directory / "scaling_cur_freq"), 1, 2**32 - 1),
            "max": bounded_int(integer_file(directory / "scaling_max_freq"), 1, 2**32 - 1),
        }
    return {"cpu_jiffies": cpu, "thermal_millic": temperatures, "cpu_frequency_khz": frequencies}


def unit_state(command, name, allowed):
    try:
        state = subprocess.run(["systemctl", command, name], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, timeout=1).stdout.strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return "unavailable"
    return state if state in allowed else "unavailable"


def service_summary():
    states = {"active", "inactive", "failed", "activating", "deactivating", "unknown"}
    return {name: unit_state("is-active", name, states) for name in SERVICES}


def boot_wants_watch():
    # The vendor path under /usr/lib contributes to PID 1's actual target
    # dependencies even when is-enabled calls this unit "disabled".
    try:
        result = subprocess.run(["systemctl", "show", "-p", "Wants", "multi-user.target"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=1)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    if result.returncode or len(result.stdout) > 16384:
        return None
    line = result.stdout.rstrip("\r\n")
    if not line.startswith("Wants=") or "\n" in line or "\r" in line:
        return None
    return "a5-2x-watch.service" in line.removeprefix("Wants=").split()


def same_process(raw_pid, raw_ticks):
    if (not isinstance(raw_pid, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", raw_pid) or
            not isinstance(raw_ticks, str) or not re.fullmatch(r"[0-9]{1,20}", raw_ticks)):
        return None
    process = read_limited(PROC / raw_pid / "stat", 4096)
    if not process or ")" not in process:
        return None
    fields = process.rsplit(")", 1)[1].split()
    return len(fields) > 19 and fields[0] != "Z" and fields[19] == raw_ticks


def installation_summary(records, services, enabled, camera):
    boot = records["boot-state"][0]
    boot_prepared = boolean(boot.get("enabled"))
    installed = marker(BASE / "installed.enabled")
    maintenance = marker(RUN / "maintenance")
    watch = unit_state("is-enabled", "a5-2x-watch", {"enabled", "enabled-runtime", "disabled", "masked", "masked-runtime"})
    boot_enabled = boot_wants_watch()
    if watch in ("masked", "masked-runtime"):
        boot_enabled = False
    launch = records["camera-launch"][0]
    gate = launch.get("status")
    gate = gate if gate in ("waiting", "ready", "deferred_timeout") else None
    launch_current = None
    if gate == "ready":
        qmmf = launch.get("qmmf")
        current_boot = read_limited(BOOT_ID, 80)
        if current_boot and launch.get("boot_id") == current_boot and isinstance(qmmf, dict):
            camera_match = same_process(launch.get("launch_pid"), launch.get("launch_start_ticks"))
            qmmf_match = same_process(qmmf.get("pid"), qmmf.get("start_ticks"))
            if None not in (camera_match, qmmf_match):
                launch_current = camera_match and qmmf_match
        elif current_boot and "boot_id" in launch:
            launch_current = False
    launch_time = bounded_int(launch.get("realtime_ns"), 1, 2**63 - 1)
    camera_modified = records["camera-status"][1]
    sdk_after_launch = (camera_modified >= launch_time
                        if camera_modified is not None and launch_time is not None else None)
    # A healthy stock SDK alone doesn't prove the extension booted. Require
    # the extension runtime, compatible launch generation, and guard status.
    signals = (installed, enabled, boot_prepared, camera["sdk_ready"], launch_current,
               sdk_after_launch, None if maintenance is None else not maintenance,
               *(None if services[name] in ("unknown", "unavailable") else services[name] == "active"
                 for name in SERVICES if name != "a5-power-trace"))
    ready = None if None in signals else True
    if False in signals or gate in ("waiting", "deferred_timeout"):
        ready = False
    return {"installed": installed, "boot_enabled": boot_enabled, "watch_enable_state": watch,
            "boot_prepared": boot_prepared, "runtime_enabled": enabled, "ready": ready,
            "maintenance": maintenance, "launch_gate": gate, "launch_generation_current": launch_current,
            "sdk_status_after_launch": sdk_after_launch}


def runtime_errors(camera, records):
    errors = []
    if camera["sdk_ready"] is False:
        errors.append("camera_sdk_unavailable")
    for filename, code in (("photo-lut.error", "photo_lut_error"), ("liveview-lut.error", "liveview_error"),
                           ("watch-unavailable.json", "watch_unavailable"),
                           ("rollback-reason.json", "rollback_recorded"), ("gui-rollback.json", "gui_rollback_recorded"),
                           ("lifecycle-write.error", "lifecycle_write_error")):
        if marker(RUN / filename):
            errors.append(code)
    if records["lut-resource-status"][0].get("available") is False:
        errors.append("lut_resource_unavailable")
    launch = records["camera-launch"][0]
    if launch.get("status") == "deferred_timeout":
        errors.append("recorder_gate_timeout")
    warmup = bounded_int(records["boot-state"][0].get("encoder_warmup_rc"), -2**31, 2**31 - 1)
    if warmup is not None and warmup != 0:
        errors.append("encoder_warmup_failed")
    return errors


def event_files():
    try:
        files = [item for item in POWER_DIR.glob("boot-*-events.*.jsonl")
                 if item.is_file() and not item.is_symlink()]
        return sorted(files, key=lambda item: item.stat().st_mtime_ns, reverse=True)[:EVENT_MAX_FILES]
    except OSError:
        return []


def power_events():
    summary = {"available": POWER_DIR.is_dir(), "files_scanned": 0, "bytes_scanned": 0,
               "lines_invalid": 0, "events": {"power": 0, "state": 0, "gui": 0, "other": 0},
               "reported_drops": 0, "recent": []}
    sender_drops = {}
    current_boot = read_limited(BOOT_ID, 80)
    now_ns = time.monotonic_ns()
    recent = []
    for path in event_files():
        try:
            with path.open("rb") as source:
                start = max(0, os.fstat(source.fileno()).st_size - EVENT_MAX_BYTES_PER_FILE)
                source.seek(start)
                raw = source.read(EVENT_MAX_BYTES_PER_FILE)
        except OSError:
            continue
        summary["files_scanned"] += 1
        summary["bytes_scanned"] += len(raw)
        lines = raw.splitlines()
        if start:
            lines = lines[1:]
        for line in lines[-EVENT_MAX_LINES_PER_FILE:]:
            try:
                item = json.loads(line)
            except (ValueError, RecursionError):
                summary["lines_invalid"] += 1
                continue
            if not isinstance(item, dict):
                summary["lines_invalid"] += 1
                continue
            event = item.get("event")
            event_class = SAFE_EVENT_CLASSES.get(event, "other") if isinstance(event, str) else "other"
            summary["events"][event_class] += 1
            dropped = item.get("drop_count")
            # Each producer reports a cumulative counter. Sum the largest
            # observed counter per boot and process, without exporting identity.
            boot = item.get("bootid")
            pid = item.get("pid")
            event_ns = bounded_int(item.get("monotonic_ns"), 1, now_ns)
            if current_boot and boot == current_boot and event_ns is not None and event_class != "other":
                recent.append((event_ns, event_class))
            if type(dropped) is int and 0 <= dropped <= 1_000_000:
                if isinstance(boot, str) and type(pid) is int:
                    sender = boot, pid
                    sender_drops[sender] = max(dropped, sender_drops.get(sender, 0))
    summary["reported_drops"] = sum(sender_drops.values())
    summary["recent"] = [{"monotonic_ns": timestamp, "class": event_class}
                         for timestamp, event_class in sorted(recent)[-12:]]
    return summary


def foundation_status():
    state, _ = json_record(RUN / "foundation-status.json")
    if state.get("protocol") != 2 or state.get("ready") is not True:
        return None
    packages = state.get("packages")
    if not isinstance(packages, dict):
        return None
    versions = {name: value for name in ("foundation", "a5CLI") if
                isinstance(value := packages.get(name), str) and re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2}", value)}
    return {"ready": True, "protocol": 2, "packages": versions}


def snapshot():
    """One bounded, read-only sample. No identifiers, log contents, or context."""
    services = service_summary()
    records = runtime_records((*RUNTIME_FIELDS, "camera-launch", "lut-resource-status"))
    now_ns, realtime_ns = time.monotonic_ns(), time.time_ns()
    camera = camera_summary(records["camera-status"][0])
    enabled = marker(RUN / "enabled")
    errors = runtime_errors(camera, records)
    return {"schema": "a5-c5-diagnostics/v1", "observed_monotonic_ns": now_ns,
            "foundation": foundation_status(),
            "runtime": runtime_summary(records, realtime_ns), "services": services,
            "camera": camera, "photo": photo_summary(camera, enabled, records, errors),
            "preview": preview_summary(records, now_ns, camera, errors),
            "installation": installation_summary(records, services, enabled, camera),
            "catalog": catalog_summary(), "errors": errors, **power_telemetry(),
            "counters": cpu_and_thermal(), "power_events": power_events()}


def measurement(started):
    records = runtime_records(("liveview-status", "consumer-gate-status", "video-lut-status"))
    return {"elapsed_seconds": round(time.monotonic() - started, 3),
            "observed_monotonic_ns": time.monotonic_ns(), "runtime": runtime_counters(records, time.time_ns()),
            **power_telemetry(), "counters": cpu_and_thermal()}


def main(argv):
    if len(argv) == 1 or argv[1] == "snapshot":
        if len(argv) != 1 and len(argv) != 2:
            raise ValueError("usage: c5_diagnostics.py [snapshot|sample SECONDS]")
        result = snapshot()
    elif len(argv) == 3 and argv[1] == "sample" and re.fullmatch(r"[0-9]{1,2}", argv[2]) and 1 <= int(argv[2]) <= 60:
        seconds = int(argv[2])
        started = time.monotonic()
        samples = []
        for second in range(seconds + 1):
            time.sleep(max(0, started + second - time.monotonic()))
            samples.append(measurement(started))
        result = {"schema": "a5-c5-diagnostics-sample/v1", "elapsed_seconds": round(time.monotonic() - started, 3),
                  "samples": samples}
    else:
        raise ValueError("usage: c5_diagnostics.py [snapshot|sample SECONDS] (SECONDS: 1..60)")
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except ValueError as error:
        print(error, file=sys.stderr)
        raise SystemExit(2)
