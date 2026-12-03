#!/usr/bin/env python3
"""Immutable CUBE import catalogue for the A5 LUT menu.

Input CUBEs are ordinary photo RGB/Rec.709 looks.  This module deliberately
does not infer, or convert, Log input encodings.
"""
from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import stat
import struct
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PHOTO_LUT = HERE.parent / "photo_lut"
if str(PHOTO_LUT) not in sys.path:
    sys.path.insert(0, str(PHOTO_LUT))
from compile_cube import compile_blob  # noqa: E402
from input_profiles import PROFILES as INPUT_PROFILES, inspect_profile  # noqa: E402

BASE = "/data/local/a5-2x"
INTERNAL_ROOT = "/mnt/media_rw/emulated/A5Enhance"
SD_ROOT = "/mnt/media_rw/sd/A5Enhance"
MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_TITLE_BYTES = 1024
NAMING_POLICY_VERSION = 2
MAX_ASSETS = 512
MAX_VISIBLE = 100
MAX_CANDIDATES = 512
MAX_SCAN_BYTES = 256 * 1024 * 1024
REPORT_NAME = "_A5_LUT_IMPORT_REPORT.txt"
REPORT_HEADER = "A5 LUT import report v1"
HEADER = struct.Struct("<4sIIIQ")
ENTRY = struct.Struct("<II96s256s32s")
VISIBLE, BUILTIN = 1, 2
BUILTINS = ((1, "LAN", "lan"), (2, "MEI", "mei"), (3, "JU", "ju"), (4, "ZHU", "zhu"))
BUILTIN_UI_NAMES = {1: "大师-兰", 2: "大师-梅", 3: "大师-菊", 4: "大师-竹"}
VIDEO_PROFILES = frozenset(("standard_rgb", "dji_dlog_m", "hlg"))
_PROFILE_PROVENANCE = Path(__file__).with_name("input_profile_provenance.json")
_hash_cache: dict[tuple[Any, ...], str] = {}
_libc = ctypes.CDLL(None, use_errno=True)
_libc.flock.argtypes = (ctypes.c_int, ctypes.c_int)
_libc.flock.restype = ctypes.c_int
_LOCK_EX, _LOCK_NB, _LOCK_UN = 2, 4, 8
_AT_FDCWD, _RENAME_NOREPLACE = -100, 1
_renameat2 = getattr(_libc, "renameat2", None)
if _renameat2 is not None:
    _renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    _renameat2.restype = ctypes.c_int


def _catalog_path(base: str) -> Path: return Path(base) / "lut-catalog.json"
def _bin_path(base: str) -> Path: return Path(base) / "lut-catalog.bin"
_VIDEO_BIN_NAMES = {"standard_rgb": "video-standard-catalog.bin", "dji_dlog_m": "video-dlogm-catalog.bin", "hlg": "video-hlg-catalog.bin"}
def _video_bin_path(base: str, profile: str) -> Path: return Path(base) / _VIDEO_BIN_NAMES[profile]
def _status_path(base: str) -> Path: return Path(base) / "lut-import-status.json"


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        dfd = os.open(str(path.parent), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try: os.fsync(dfd)
        finally: os.close(dfd)
    except Exception:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def _json_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _file_signature(st: os.stat_result) -> tuple[int, int, int, int, int]:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _sha_file(path: str) -> str:
    before = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode): raise ValueError("asset is not a regular file")
    key = (path,) + _file_signature(before)
    hit = _hash_cache.get(key)
    if hit: return hit
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or _file_signature(opened) != _file_signature(before):
            raise ValueError("asset changed before hashing")
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk: break
            h.update(chunk)
        after = os.fstat(fd)
        if _file_signature(after) != _file_signature(opened):
            raise ValueError("asset changed while hashing")
    finally:
        os.close(fd)
    result = h.hexdigest(); _hash_cache[key] = result
    return result


def _ui_name(name: str, asset_id: int) -> str:
    # Keep text valid and predictable for both the 96-byte native field and UI.
    name = "".join(c for c in name if c >= " " and c != "\x7f").strip() or "LUT"
    def fits(value: str) -> bool:
        return (len(value.encode("utf-8")) <= 95 and
                sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in value) <= 16)
    if fits(name): return name
    # Keep the work recognisable on the native narrow list when a creator's
    # account name is long. The full TITLE remains in the JSON catalogue.
    author, separator, work = name.partition("-")
    if separator and author and work and fits("…-" + work):
        prefix = ""
        for char in author:
            if not fits(prefix + char + "…-" + work): break
            prefix += char
        if prefix: return prefix + "…-" + work
    suffix = "~%04x" % (asset_id & 0xffff)
    out, width = [], 0
    for char in name:
        add = 2 if unicodedata.east_asian_width(char) in "WF" else 1
        candidate = "".join(out) + char + suffix
        if width + add + len(suffix) > 16 or len(candidate.encode("utf-8")) > 95: break
        out.append(char); width += add
    return "".join(out) + suffix


def _read_builtin_labels(base: str) -> dict[str, Any]:
    """Optional first-install labels, scoped to the compiled asset digest."""
    path = Path(base) / "builtin-labels.json"
    try:
        if path.is_symlink() or path.stat().st_size > 8192:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _builtin_label(asset_id: int, sha: str, labels: dict[str, Any]) -> str:
    item = labels.get(str(asset_id))
    if isinstance(item, dict) and item.get("sha256") == sha:
        name = item.get("name")
        if isinstance(name, str) and name.strip() and all(ch.isprintable() for ch in name):
            return _ui_name(name.strip(), asset_id)
    return BUILTIN_UI_NAMES[asset_id]


def _name_fits(value: str) -> bool:
    """The narrow native list accepts <=95 UTF-8 bytes and <=16 display cells."""
    if not isinstance(value, str) or not value:
        return False
    if any(char < " " or char == "\x7f" for char in value):
        return False
    return (len(value.encode("utf-8")) <= 95 and
            sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in value) <= 16)


def _display_name(asset: dict[str, Any]) -> str:
    override = asset.get("display_name")
    return override if _name_fits(override) else asset["ui_name"]


def normalize_order(catalog: dict[str, Any]) -> list[int]:
    """Every asset exactly once: persisted display order first, then id order."""
    ids = [asset["id"] for asset in catalog["assets"]]
    known = set(ids)
    order = catalog.get("display_order")
    ordered: list[int] = []
    if isinstance(order, list):
        ordered = [asset_id for asset_id in order if type(asset_id) is int and asset_id in known and asset_id not in ordered]
    ordered.extend(sorted(asset_id for asset_id in ids if asset_id not in ordered))
    return ordered


def reconcile_builtins(catalog: dict[str, Any], base: str = BASE) -> bool:
    """Re-run only when the four installed builtin blobs actually changed."""
    labels = _read_builtin_labels(base)
    changed = False
    for asset_id, name, leaf in BUILTINS:
        path = str(Path(base) / "photo-luts" / (leaf + ".a5lt"))
        if not os.path.isfile(path):
            continue
        sha = _sha_file(path)
        asset = next(a for a in catalog["assets"] if a.get("id") == asset_id)
        wanted = {"name": name, "path": path, "sha256": sha,
                  "ui_name": _builtin_label(asset_id, sha, labels)}
        for key, value in wanted.items():
            if asset.get(key) != value:
                asset[key] = value
                changed = True
    return changed


def _raw_catalog(base: str = BASE) -> dict[str, Any]:
    with _catalog_path(base).open("rb") as source:
        value = json.load(source)
    if not isinstance(value, dict): raise ValueError("invalid LUT catalog")
    return value


def _serialize(catalog: dict[str, Any], base: str = BASE) -> None:
    """Validate, bump generation and publish one catalog translation unit."""
    catalog.pop("display_order", None) if catalog.get("display_order") is None else None
    catalog["display_order"] = normalize_order(catalog)
    if catalog.get("display_order") == sorted(catalog["display_order"]):
        # Keep the file small when the persisted order is exactly id order.
        catalog.pop("display_order")
    catalog["generation"] = int(catalog.get("generation", 1)) + 1
    _publish_catalog(catalog, base, force=True)
    read_catalog(base)


def _builtin_assets(base: str) -> list[dict[str, Any]]:
    out = []
    if not any((Path(base) / "photo-luts" / (leaf + ".a5lt")).exists() for _, _, leaf in BUILTINS):
        return out
    labels = _read_builtin_labels(base)
    for asset_id, name, leaf in BUILTINS:
        path = str(Path(base) / "photo-luts" / (leaf + ".a5lt"))
        if not os.path.exists(path):
            raise ValueError(f"missing builtin LUT: {path}")
        sha = _sha_file(path)
        out.append({"id": asset_id, "name": name, "ui_name": _builtin_label(asset_id, sha, labels), "path": path,
                    "sha256": sha, "builtin": True, "visible": True,
                    "input_profile": "photo-rgb-709", "video_input_profile": "standard_rgb",
                    "video_profile_evidence": [{"kind": "builtin_rec709"}], "video_profile_warnings": [],
                    "sources": [], "tombstone": False})
    return out


def _provenance() -> dict[str, str]:
    try:
        value = json.loads(_PROFILE_PROVENANCE.read_text(encoding="utf-8"))
        records = value.get("compiled_sha256", {}) if isinstance(value, dict) else {}
        return {sha: profile for sha, profile in records.items()
                if isinstance(sha, str) and isinstance(profile, str) and profile in INPUT_PROFILES}
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def _ensure_video_fields(catalog: dict[str, Any]) -> None:
    """Upgrade legacy photo-only records without treating their 709 label as proof."""
    trusted = _provenance()
    for asset in catalog.get("assets", []):
        if asset.get("builtin"):
            asset.setdefault("video_input_profile", "standard_rgb")
            asset.setdefault("video_profile_evidence", [{"kind": "builtin_rec709"}])
        else:
            asset.setdefault("video_input_profile", trusted.get(asset.get("sha256"), "unknown"))
            asset.setdefault("video_profile_evidence", ([{"kind": "trusted_provenance", "profile": trusted[asset["sha256"]]}]
                                                            if asset.get("sha256") in trusted else []))
        asset.setdefault("video_profile_warnings", [])


def _asset_video_profile(asset: dict[str, Any]) -> str:
    profile = asset.get("video_input_profile", "unknown")
    return profile if profile in INPUT_PROFILES else "unknown"


def filter_catalog_for_video(catalog: dict[str, Any], profile: str) -> dict[str, Any]:
    """Pure derived view; unknown modes fail closed and never alter photo rows."""
    out = dict(catalog); out["assets"] = []
    for original in catalog.get("assets", []):
        asset = dict(original)
        asset["visible"] = bool(asset.get("visible")) and profile in VIDEO_PROFILES and _asset_video_profile(asset) == profile
        out["assets"].append(asset)
    return out


def bootstrap_catalog(base: str = BASE) -> dict[str, Any]:
    """Explicitly create the initial catalogue; never repairs a corrupt one."""
    path = _catalog_path(base)
    if path.exists(): return read_catalog(base)
    catalog = {"schema": 1, "generation": 1, "next_id": 5,
               "cache_root": str(Path(INTERNAL_ROOT) / ".a5-luts" / "cache"), "assets": _builtin_assets(base)}
    _publish_catalog(catalog, base, force=True)
    return catalog


def read_catalog(base: str = BASE) -> dict[str, Any]:
    with _catalog_path(base).open("rb") as source:
        catalog = json.load(source)
    if not isinstance(catalog, dict) or catalog.get("schema") != 1 or not isinstance(catalog.get("assets"), list):
        raise ValueError("invalid LUT catalog")
    if any(not isinstance(a, dict) for a in catalog["assets"]): raise ValueError("invalid LUT asset")
    ids = [a.get("id") for a in catalog["assets"]]
    if (len(ids) > MAX_ASSETS or any(type(i) is not int or not 0 < i <= 0xffffffff for i in ids) or
            len(ids) != len(set(ids)) or (set(ids) & set(range(1, 5)) not in (set(), set(range(1, 5))))):
        raise ValueError("invalid LUT catalog identities")
    cache_root = catalog.get("cache_root")
    if not isinstance(cache_root, str) or not os.path.isabs(cache_root):
        raise ValueError("invalid LUT cache root")
    if base == BASE and cache_root != str(Path(INTERNAL_ROOT) / '.a5-luts' / 'cache'):
        raise ValueError("LUT cache outside owned internal storage")
    if sum(bool(a.get("visible")) for a in catalog["assets"]) > MAX_VISIBLE:
        raise ValueError("invalid visible LUT count")
    for asset in catalog["assets"]:
        required = ("id", "name", "ui_name", "path", "sha256", "builtin", "visible", "input_profile", "sources", "tombstone")
        if not isinstance(asset, dict) or any(key not in asset for key in required): raise ValueError("invalid LUT asset")
        if (not isinstance(asset["name"], str) or not isinstance(asset["ui_name"], str) or
                not isinstance(asset["path"], str) or not os.path.isabs(asset["path"]) or ".." in Path(asset["path"]).parts or
                type(asset["builtin"]) is not bool or type(asset["visible"]) is not bool or
                type(asset["tombstone"]) is not bool or not isinstance(asset["sources"], list) or
                not isinstance(asset["input_profile"], str)):
            raise ValueError("invalid LUT asset fields")
        if asset["input_profile"] != "photo-rgb-709": raise ValueError("invalid LUT input profile")
        if asset["tombstone"] and asset["visible"]: raise ValueError("tombstoned LUT is visible")
        try: sha = bytes.fromhex(asset["sha256"])
        except (TypeError, ValueError): raise ValueError("invalid LUT asset hash") from None
        if len(sha) != 32: raise ValueError("invalid LUT asset hash")
        expected_cache = str(Path(cache_root) / (asset["sha256"] + ".a5lt"))
        if not asset["builtin"] and asset["path"] != expected_cache:
            raise ValueError("invalid LUT cache path")
        if asset["builtin"] and asset["sources"]: raise ValueError("builtin LUT has source aliases")
        if not asset["builtin"]:
            for source in asset["sources"]:
                signature = source.get("signature") if isinstance(source, dict) else None
                if (not isinstance(source, dict) or source.get("volume") not in ("internal", "sd") or
                        not isinstance(source.get("path"), str) or not os.path.isabs(source["path"]) or
                        not isinstance(signature, list) or len(signature) != 5 or
                        any(type(v) is not int for v in signature)):
                    raise ValueError("invalid LUT source alias")
    for asset_id, name, leaf in BUILTINS:
        if asset_id not in ids:
            continue
        asset = next(a for a in catalog["assets"] if a.get("id") == asset_id)
        if not asset.get("builtin") or asset.get("name") != name or asset.get("path") != str(Path(base) / "photo-luts" / (leaf + ".a5lt")):
            raise ValueError("invalid builtin LUT identity")
        if not os.path.exists(asset["path"]) or _sha_file(asset["path"]) != asset["sha256"]:
            raise ValueError("builtin LUT unavailable")
    order = catalog.get("display_order")
    if order is not None:
        if (not isinstance(order, list) or
                any(type(asset_id) is not int or asset_id not in set(ids) for asset_id in order) or
                len(set(order)) != len(order)):
            raise ValueError("invalid LUT display order")
    for asset in catalog["assets"]:
        if "display_name" in asset and not _name_fits(asset.get("display_name")):
            raise ValueError("invalid LUT display name")
    if (type(catalog.get("next_id")) is not int or not 5 <= catalog["next_id"] <= 0xffffffff or
            type(catalog.get("generation")) is not int or catalog["generation"] < 1 or
            catalog["next_id"] <= max(ids, default=0)):
        raise ValueError("invalid LUT catalog next_id")
    _ensure_video_fields(catalog)
    for asset in catalog["assets"]:
        if (_asset_video_profile(asset) not in INPUT_PROFILES or
                not isinstance(asset.get("video_profile_evidence"), list) or
                not isinstance(asset.get("video_profile_warnings"), list)):
            raise ValueError("invalid video input profile metadata")
    return catalog


def _ordered_assets(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    by_id = {asset["id"]: asset for asset in catalog["assets"]}
    return [by_id[asset_id] for asset_id in normalize_order(catalog)]


def _native_bytes(catalog: dict[str, Any], base: str) -> bytes:
    assets = _ordered_assets(catalog)
    if len(assets) > MAX_ASSETS: raise ValueError("catalog capacity exceeded")
    body = bytearray()
    for asset in assets:
        asset_id = asset["id"]
        if not isinstance(asset_id, int) or not 0 < asset_id <= 0xffffffff: raise ValueError("invalid asset id")
        path = asset["path"]
        # Only the immutable cache and original builtins may enter native view.
        builtin_root = str(Path(base) / "photo-luts") + os.sep
        cache_root = str(catalog.get("cache_root", "")) + os.sep
        if not ((asset.get("builtin") and path.startswith(builtin_root)) or
                (not asset.get("builtin") and cache_root != os.sep and path.startswith(cache_root))):
            raise ValueError("invalid asset path")
        if ".." in Path(path).parts: raise ValueError("asset path traversal")
        name = _display_name(asset).encode("utf-8")
        encoded_path = path.encode("utf-8")
        if len(name) > 95 or len(encoded_path) > 255: raise ValueError("native field too long")
        sha = bytes.fromhex(asset["sha256"])
        if len(sha) != 32: raise ValueError("invalid asset hash")
        flags = (VISIBLE if asset.get("visible") else 0) | (BUILTIN if asset.get("builtin") else 0)
        body += ENTRY.pack(asset_id, flags, name + b"\0" * (96 - len(name)),
                           encoded_path + b"\0" * (256 - len(encoded_path)), sha)
    return HEADER.pack(b"A5LC", 1, len(assets), 0, catalog["generation"]) + body


def _effective(catalog: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [(a["id"], a["name"], _display_name(a), a["path"], a["sha256"], bool(a.get("visible")), bool(a.get("builtin")),
             _asset_video_profile(a), a.get("video_profile_evidence", []), a.get("video_profile_warnings", []))
            for a in _ordered_assets(catalog)]


def _publish_catalog(catalog: dict[str, Any], base: str, force: bool = False) -> None:
    # JSON is canonical and intentionally becomes durable before its derived view.
    _atomic(_catalog_path(base), _json_bytes(catalog))
    _atomic(_bin_path(base), _native_bytes(catalog, base))
    for profile in sorted(VIDEO_PROFILES):
        _atomic(_video_bin_path(base, profile), _native_bytes(filter_catalog_for_video(catalog, profile), base))


def resolve_asset(asset_id: int, base: str = BASE, visible: bool = False, verify: bool = True) -> dict[str, Any]:
    catalog = read_catalog(base)
    asset = next((a for a in catalog["assets"] if a["id"] == asset_id), None)
    if asset is None or (visible and not asset.get("visible")):
        raise ValueError("unknown or unavailable LUT asset")
    if verify and _sha_file(asset["path"]) != asset["sha256"]:
        raise ValueError("LUT asset hash mismatch")
    return dict(asset)


def _mounted(root: str) -> bool:
    target = os.path.realpath(root)
    try:
        with open("/proc/mounts", encoding="utf-8") as mounts:
            return any(os.path.realpath(line.split()[1].replace("\\040", " ")) == target for line in mounts if len(line.split()) >= 2)
    except OSError:
        return False


def _source_files(root: str, maximum: int, bytes_left: int) -> tuple[list[tuple[str, tuple[int, int, int, int, int]]], list[str]]:
    folder = Path(root) / "LUT"; found, errors = [], []
    if not folder.exists():
        try: folder.mkdir(mode=0o700, parents=False, exist_ok=True)
        except OSError as exc: return found, [f"LUT: cannot create folder: {exc}"]
    try:
        folder_stat = folder.stat(follow_symlinks=False)
        if stat.S_ISLNK(folder_stat.st_mode) or not stat.S_ISDIR(folder_stat.st_mode):
            return found, ["LUT: not a real directory"]
    except OSError as exc: return found, [f"LUT: {exc}"]
    for item in sorted(folder.iterdir(), key=lambda x: x.name.casefold()):
        try:
            # macOS copies AppleDouble sidecars alongside real files on FAT/exFAT.
            # They are metadata, not malformed user LUTs.
            if item.name.startswith("._"):
                continue
            st = item.stat(follow_symlinks=False)
            if item.is_symlink() or not stat.S_ISREG(st.st_mode):
                if item.suffix.casefold() == ".cube": errors.append(f"{item.name}: not a regular file")
                continue
            if item.suffix.casefold() != ".cube": continue
            if st.st_size > MAX_SOURCE_BYTES: errors.append(f"{item.name}: exceeds 32MiB"); continue
            if len(found) >= maximum: errors.append(f"{item.name}: candidate limit {MAX_CANDIDATES} reached"); break
            if st.st_size > bytes_left: errors.append(f"{item.name}: scan input limit {MAX_SCAN_BYTES} reached"); break
            bytes_left -= st.st_size
            found.append((str(item), _file_signature(st)))
        except OSError as exc: errors.append(f"{item.name}: {exc}")
    return found, errors


def _title_value(line: bytes) -> tuple[str | None, str]:
    """Parse one TITLE directive without changing the numerical CUBE parser.

    This deliberately stops being a CUBE parser at the header boundary.  A bad
    display title is metadata-only: the caller falls back to the filename.
    """
    value = line[5:].strip()
    if not value:
        return None, "malformed"
    if value.startswith(b'"'):
        end = 1
        while end < len(value) and value[end:end + 1] != b'"':
            end += 1
        # Resolve files in the field sometimes retain an author suffix after
        # the quoted value (for example: TITLE "Mara" LUT by ...).  The first
        # complete quoted string is the standard display payload; anything
        # after it is deliberately metadata we do not interpret.
        if end == len(value):
            return None, "malformed"
        value = value[1:end]
    try:
        title = value.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None, "malformed"
    if not title:
        return None, "missing"
    if len(title.encode("utf-8")) > MAX_TITLE_BYTES:
        return None, "oversize"
    folded = title.casefold()
    if folded in ("generated by resolve", "lumix lab", "generated by lumix lab",
                  "generated by resolve/lumix lab", "untitled") or (
            folded.startswith("filter") and folded[6:].isdigit()):
        return None, "placeholder"
    return title, "valid"


def _is_title_directive(line: bytes) -> bool:
    """True only for the CUBE TITLE token, never e.g. TITLE_OTHER."""
    stripped = line.lstrip()
    if not stripped:
        return False
    token = stripped.split(None, 1)[0]
    return token.upper() == b"TITLE"


def _read_title(path: str, signature: tuple[int, int, int, int, int]) -> tuple[str | None, str]:
    """Read only the directive header, safely, and never consume LUT data."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or _file_signature(before) != signature:
            raise ValueError("source changed before title read")
        if before.st_size > MAX_SOURCE_BYTES:
            return None, "oversize"
        pending = b""; first = True; consumed = 0
        while True:
            # The pre-stat is not itself a read limit: a writer could grow the
            # file after it.  Keep every header read bounded independently.
            chunk = os.read(fd, min(4096, MAX_SOURCE_BYTES + 1 - consumed))
            if not chunk:
                break
            consumed += len(chunk)
            if consumed > MAX_SOURCE_BYTES:
                raise ValueError("source exceeds size limit while title reading")
            pending += chunk
            while b"\n" in pending:
                raw, pending = pending.split(b"\n", 1)
                if first:
                    raw = raw.removeprefix(b"\xef\xbb\xbf"); first = False
                raw = raw.rstrip(b"\r")
                # Comments are stripped only outside a quoted TITLE, so # is
                # preserved in a legitimate quoted name.
                quoted = _is_title_directive(raw) and b'"' in raw
                line = raw if quoted else raw.split(b"#", 1)[0]
                line = line.strip()
                if not line:
                    continue
                if _is_title_directive(line):
                    return _title_value(line)
                # Header directives are alphabetic; the first other line is
                # data (or malformed numerical content) and must not be read.
                if not line[:1].isalpha():
                    return None, "missing"
            if len(pending) > 8192:
                return None, "malformed"
        if pending:
            raw = pending.removeprefix(b"\xef\xbb\xbf") if first else pending
            line = raw.rstrip(b"\r").strip()
            if _is_title_directive(line):
                return _title_value(line)
        return None, "missing"
    finally:
        after = os.fstat(fd)
        os.close(fd)
        if _file_signature(after) != signature:
            raise ValueError("source changed while title reading")


def _cube_content_sha256(path: str, signature: tuple[int, int, int, int, int]) -> str:
    """Hash source bytes excluding TITLE lines to recognise title-only edits.

    The initial UTF-8 BOM is excluded like the CUBE compiler does.  Chunked
    line splitting avoids repeatedly copying a whole 65³ grid remainder.
    """
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or _file_signature(before) != signature:
            raise ValueError("source changed before content check")
        digest = hashlib.sha256(); first = True; consumed = 0; pending = b""

        def add(line: bytes) -> None:
            nonlocal first
            payload = line.removeprefix(b"\xef\xbb\xbf") if first else line
            first = False
            # Keep exact non-TITLE bytes, including CR/LF, so a title-only
            # edit is the only metadata update eligible to skip compilation.
            directive = payload.rstrip(b"\r\n")
            if not _is_title_directive(directive):
                digest.update(payload)

        while True:
            chunk = os.read(fd, min(64 * 1024, MAX_SOURCE_BYTES + 1 - consumed))
            if not chunk:
                if pending:
                    add(pending)
                break
            consumed += len(chunk)
            if consumed > MAX_SOURCE_BYTES:
                raise ValueError("source exceeds size limit while content checking")
            pieces = (pending + chunk).split(b"\n")
            pending = pieces.pop()
            if len(pending) > 8192:
                raise ValueError("source line too long while content checking")
            for piece in pieces:
                add(piece + b"\n")
        after = os.fstat(fd)
        if _file_signature(after) != signature:
            raise ValueError("source changed while content checking")
        return digest.hexdigest()
    finally:
        os.close(fd)


def _lock(base: str) -> int | None:
    Path(base).mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(str(Path(base) / ".lut-catalog.lock"), os.O_WRONLY | os.O_CREAT, 0o600)
    if _libc.flock(fd, _LOCK_EX | _LOCK_NB) != 0:
        code = ctypes.get_errno()
        os.close(fd)
        if code in (errno.EACCES, errno.EAGAIN): return None
        raise OSError(code, os.strerror(code))
    return fd


def _unlock(fd: int) -> None:
    """Release an advisory catalogue lock (kept public-to-module for host tests)."""
    if _libc.flock(fd, _LOCK_UN) != 0:
        code = ctypes.get_errno(); raise OSError(code, os.strerror(code))


def _publish_noreplace(tmp_name: str, target: Path) -> bool:
    """Atomically publish a cache file without ever replacing an existing one.

    Device volumes are exFAT: use Linux renameat2 rather than link(2).  APFS
    is only a host-test fallback; a non-Linux/non-Darwin target fails closed.
    """
    if _renameat2 is not None:
        if _renameat2(_AT_FDCWD, os.fsencode(tmp_name), _AT_FDCWD, os.fsencode(target), _RENAME_NOREPLACE) == 0:
            return True
        code = ctypes.get_errno()
        if code == errno.EEXIST: return False
        raise OSError(code, os.strerror(code))
    if sys.platform == "darwin":
        try:
            os.link(tmp_name, target, follow_symlinks=False)
            return True
        except FileExistsError:
            return False
    raise OSError(errno.ENOSYS, "renameat2(RENAME_NOREPLACE) unavailable; refusing cache overwrite")


def _volume_record(root: str, require_mounts: bool) -> dict[str, Any]:
    mounted = (_mounted(str(Path(root).parent)) and Path(root).is_dir()
               if require_mounts else Path(root).is_dir())
    return {"root": root, "mounted": mounted, "scanned": mounted}


def _report_text(visible: int, successful: list[str], errors: list[str], capacity: bool,
                 profile_warnings: list[str] | None = None) -> bytes:
    lines = [REPORT_HEADER, "",
             f"Visible selections: {visible}/100 (including any privately imported looks).",
             "Accepted CUBE files this scan:"]
    lines.extend("- " + name for name in successful[:160])
    if len(successful) > 160: lines.append("- further accepted names omitted from this report")
    lines += ["", "Invalid or skipped files:"]
    lines.extend("- " + error for error in errors[:160])
    if len(errors) > 160: lines.append("- further errors omitted from this report")
    lines += ["", "Capacity: " + ("100 visible selections reached; admitted imports may be hidden." if capacity else "within the 100 visible-selection limit."),
              "Input boundary: CUBE is treated as an ordinary photo RGB/Rec.709 look; no automatic Log conversion is applied."]
    if profile_warnings:
        lines += ["", "Video input metadata warnings (photo import remains available):"]
        lines.extend("- " + item for item in profile_warnings[:80])
    raw = ("\n".join(lines) + "\n").encode("utf-8")
    if len(raw) <= 16 * 1024: return raw
    # Keep the required header and boundary even for pathological filenames/errors.
    tail = ("\nReport truncated at 16KiB.\n" + lines[-1] + "\n").encode("utf-8")
    budget = 16 * 1024 - len(tail)
    clipped = raw[:budget]
    while clipped:
        try: clipped.decode("utf-8"); break
        except UnicodeDecodeError: clipped = clipped[:-1]
    return clipped + tail


def _write_report(folder: Path, content: bytes) -> str | None:
    """Write only our report; an unrelated same-name file is never overwritten."""
    target = folder / REPORT_NAME
    try:
        try:
            st = os.lstat(target)
        except FileNotFoundError:
            st = None
        if st is not None:
            if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
                return "report not written: existing report path is not a regular file"
            fd = os.open(str(target), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            try:
                if not os.read(fd, len(REPORT_HEADER.encode("utf-8"))).decode("utf-8", "replace") == REPORT_HEADER:
                    return "report not written: existing same-name file has an unknown header"
            finally: os.close(fd)
        _atomic(target, content)
    except OSError as exc:
        return f"report not written: {exc}"
    return None


def _set_visible(catalog: dict[str, Any]) -> None:
    count = 0
    for asset in sorted(catalog["assets"], key=lambda a: a["id"]):
        desired = bool(asset.get("builtin") or (asset.get("sources") and not asset.get("tombstone"))) and count < MAX_VISIBLE
        asset["visible"] = desired
        if desired: count += 1


def _sync_visible_import_names(catalog: dict[str, Any], base: str = BASE) -> None:
    """Choose persisted alias metadata without changing an asset identity."""
    labels = _read_builtin_labels(base)
    for asset in catalog["assets"]:
        if asset.get("builtin"):
            asset["ui_name"] = _builtin_label(asset["id"], asset["sha256"], labels)
            continue
        if not asset.get("sources"):
            continue
        ordered = sorted(asset["sources"], key=lambda source: (
            0 if source["volume"] == "internal" else 1, source["path"].casefold()))
        # Imported LUTs are named by the file the user copied.  Third-party
        # CUBE TITLE metadata is not trustworthy: some files contain a bare
        # number ("3") and some contain GBK bytes that are accidentally valid
        # UTF-8 (for example "ͨ͸").  Those names render as "3" or missing-glyph
        # boxes in the camera UI.  Keep TITLE as metadata, but never let it
        # replace a real filename.
        name = Path(ordered[0]["path"]).stem
        asset["name"] = name
        asset["ui_name"] = _ui_name(name, asset["id"])
        if "display_name" in asset and not _name_fits(asset.get("display_name")):
            asset.pop("display_name", None)


def _source_key(volume: str, path: str) -> tuple[str, str]: return volume, path


def _refresh_source_profile(source: dict[str, Any], path: str, signature: tuple[int, int, int, int, int],
                            asset: dict[str, Any] | None) -> None:
    trusted = _provenance().get(asset.get("sha256")) if asset else None
    inspection = inspect_profile(path, expected_signature=signature, trusted_profile=trusted)
    source["input_profile_inspection"] = inspection


def _refresh_asset_video_profile(asset: dict[str, Any]) -> None:
    """Aggregate alias facts without treating unknown/legacy photo labels as RGB.

    A compiled-SHA provenance record is durable asset evidence, not a fact that
    belongs to whichever source alias happened to be scanned most recently.
    Conversely, a currently readable alias with invalid or contradictory
    metadata is an explicit failure to classify and must remain fail-closed;
    provenance is retained for explanation but must not silently turn it into
    standard RGB.  An offline volume is not re-read, so its last verified
    inspection remains an ordinary alias fact.
    """
    if asset.get("builtin"):
        asset["video_input_profile"] = "standard_rgb"
        asset["video_profile_evidence"] = [{"kind": "builtin_rec709"}]
        asset["video_profile_warnings"] = []
        return
    inspections = [(source, source.get("input_profile_inspection")) for source in asset.get("sources", [])]
    known = {record.get("profile") for _, record in inspections
             if isinstance(record, dict) and record.get("profile") in INPUT_PROFILES and record.get("profile") != "unknown"}
    invalid = [record for _, record in inspections
               if isinstance(record, dict) and record.get("profile") == "unknown" and record.get("warnings")]
    warnings: list[str] = []
    evidence: list[dict[str, Any]] = []
    for source, record in inspections:
        if not isinstance(record, dict):
            continue
        evidence.append({"volume": source.get("volume"), "path": source.get("path"),
                         "profile": record.get("profile"), "evidence": record.get("evidence", [])})
        warnings.extend(str(item) for item in record.get("warnings", []) if isinstance(item, str))
    trusted = _provenance().get(asset.get("sha256"))
    if trusted:
        # Keep this asset-level fact across re-scans, aliases, and a temporarily
        # offline source volume.  It is supplemental when fresh explicit
        # metadata selects another valid input profile.
        evidence.append({"kind": "trusted_provenance", "profile": trusted})
    if invalid:
        profile = "unknown"
    elif len(known) > 1:
        profile = "unknown"; warnings.append("conflicting known input profiles across source aliases")
    elif len(known) == 1:
        profile = next(iter(known))
    else:
        profile = trusted or "unknown"
    asset["video_input_profile"] = profile
    asset["video_profile_evidence"] = evidence
    asset["video_profile_warnings"] = sorted(set(warnings))


def load_catalog(base: str = BASE) -> dict[str, Any]:
    """Read, or bootstrap, while repairing only the four builtin blob pins."""
    try:
        return read_catalog(base)
    except FileNotFoundError:
        return bootstrap_catalog(base)
    except Exception:
        raw = _raw_catalog(base)
        if reconcile_builtins(raw, base):
            _publish_catalog(raw, base, force=True)
            return read_catalog(base)
        raise


def scan_catalog(base: str = BASE, internal_root: str = INTERNAL_ROOT, sd_root: str = SD_ROOT,
                 require_mounts: bool = True, request_token: int = 0) -> dict[str, Any]:
    started = time.monotonic_ns(); fd = _lock(base)
    if fd is None:
        return {"schema": 1, "state": "deferred", "generation": 0, "request_token": request_token,
                "visible_count": 0, "invalid_count": 0, "errors": [], "warnings": ["scan already running"],
                "started_ns": started, "completed_ns": time.monotonic_ns(), "volumes": {}}
    try:
        try: catalog = load_catalog(base)
        except Exception as exc:
            return _status(base, "error", 0, request_token, [], [f"catalog: {exc}"], {}, started)
        before = _effective(catalog)
        volumes = {"internal": _volume_record(internal_root, require_mounts),
                   "sd": _volume_record(sd_root, require_mounts)}
        errors: list[str] = []; warnings: list[str] = []
        successful: dict[str, list[str]] = {"internal": [], "sd": []}
        discovered: list[tuple[str, str, tuple[int, int, int, int]]] = []
        total_bytes = MAX_SCAN_BYTES
        for volume, root in (("internal", internal_root), ("sd", sd_root)):
            if not volumes[volume]["mounted"]: continue
            files, file_errors = _source_files(root, MAX_CANDIDATES - len(discovered), total_bytes)
            total_bytes -= sum(signature[2] for _, signature in files)
            errors.extend(file_errors)
            discovered += [(volume, path, signature) for path, signature in files]
        current = {_source_key(v, p) for v, p, _ in discovered}
        # Accessible volume disappearance removes aliases; absent SD does not.
        for asset in catalog["assets"]:
            if asset.get("builtin"): continue
            aliases = asset.setdefault("sources", [])
            asset["sources"] = [s for s in aliases if not (volumes.get(s.get("volume"), {}).get("mounted") and
                                                             _source_key(s.get("volume"), s.get("path")) not in current)]
            if not asset["sources"]: asset["tombstone"] = True
        by_source = {(s.get("volume"), s.get("path")): a for a in catalog["assets"] for s in a.get("sources", [])}
        source_records = {(s.get("volume"), s.get("path")): s for a in catalog["assets"] for s in a.get("sources", [])}
        by_hash = {a["sha256"]: a for a in catalog["assets"] if not a.get("builtin")}
        cache = Path(os.path.abspath(internal_root)) / ".a5-luts" / "cache"
        if discovered and not volumes["internal"]["mounted"]:
            errors.append("internal cache volume unavailable")
            discovered = []
        catalog["cache_root"] = str(cache)
        for volume, source, signature in discovered:
            previous = by_source.get(_source_key(volume, source))
            try:
                old_source = source_records.get(_source_key(volume, source))
                if old_source is not None:
                    _refresh_source_profile(old_source, source, signature, previous)
                if previous and old_source and tuple(old_source.get("signature", ())) == signature:
                    # Pre-policy records gain title metadata with a bounded
                    # header read only; their immutable compiled cache is not
                    # rebuilt for a naming migration.
                    if old_source.get("naming_policy") != NAMING_POLICY_VERSION:
                        title, title_status = _read_title(source, signature)
                        old_source.update({"naming_policy": NAMING_POLICY_VERSION,
                                           "title": title, "title_status": title_status})
                    if _sha_file(previous["path"]) == previous["sha256"]:
                        successful[volume].append(Path(source).name)
                        continue
                title, title_status = _read_title(source, signature)
                content_sha = _cube_content_sha256(source, signature)
                if previous and old_source and old_source.get("content_sha256") == content_sha and _sha_file(previous["path"]) == previous["sha256"]:
                    old_source.update({"signature": list(signature), "naming_policy": NAMING_POLICY_VERSION,
                                       "title": title, "title_status": title_status,
                                       "content_sha256": content_sha})
                    successful[volume].append(Path(source).name)
                    continue
                blob, meta = compile_blob(source, max_bytes=MAX_SOURCE_BYTES)
                after = os.stat(source, follow_symlinks=False)
                if _file_signature(after) != signature:
                    raise ValueError("source changed while reading")
                sha = hashlib.sha256(blob).hexdigest(); target = cache / (sha + ".a5lt")
                cache.mkdir(mode=0o700, parents=True, exist_ok=True)
                if target.exists():
                    if _sha_file(str(target)) != sha: raise ValueError("immutable cache hash mismatch")
                else:
                    tmp_fd, tmp_name = tempfile.mkstemp(prefix="." + sha + ".", suffix=".a5lt.tmp", dir=cache)
                    try:
                        with os.fdopen(tmp_fd, "wb") as out:
                            out.write(blob); out.flush(); os.fsync(out.fileno())
                        if not _publish_noreplace(tmp_name, target):
                            if _sha_file(str(target)) != sha: raise ValueError("immutable cache hash mismatch")
                        dfd = os.open(str(cache), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                        try: os.fsync(dfd)
                        finally: os.close(dfd)
                    finally:
                        try: os.unlink(tmp_name)
                        except FileNotFoundError: pass
                if previous and previous["sha256"] == sha:
                    # A TITLE-only edit is a naming update, not a new asset.
                    old_source = source_records[_source_key(volume, source)]
                    old_source.update({"signature": list(signature), "naming_policy": NAMING_POLICY_VERSION,
                                       "title": title, "title_status": title_status,
                                       "content_sha256": content_sha})
                    successful[volume].append(Path(source).name)
                    continue
                if previous:
                    previous["sources"] = [s for s in previous["sources"] if _source_key(s["volume"], s["path"]) != _source_key(volume, source)]
                    if not previous["sources"]: previous["tombstone"] = True
                asset = by_hash.get(sha)
                if asset is None:
                    if len(catalog["assets"]) >= MAX_ASSETS: raise ValueError("catalog historical capacity 512 reached")
                    asset_id = catalog["next_id"]; catalog["next_id"] += 1
                    stem = Path(source).stem
                    asset = {"id": asset_id, "name": stem, "ui_name": _ui_name(stem, asset_id), "path": str(target),
                             "sha256": sha, "builtin": False, "visible": False, "input_profile": "photo-rgb-709",
                             "video_input_profile": "unknown", "video_profile_evidence": [], "video_profile_warnings": [],
                             "sources": [], "tombstone": False, "cube": meta}
                    catalog["assets"].append(asset); by_hash[sha] = asset
                asset["tombstone"] = False
                source_alias = {"volume": volume, "path": source, "signature": list(signature),
                                "naming_policy": NAMING_POLICY_VERSION, "title": title,
                                "title_status": title_status, "content_sha256": content_sha}
                _refresh_source_profile(source_alias, source, signature, asset)
                asset["sources"].append(source_alias)
                by_source[_source_key(volume, source)] = asset
                successful[volume].append(Path(source).name)
            except Exception as exc:
                errors.append(f"{Path(source).name}: {exc}")
        for asset in catalog["assets"]:
            _refresh_asset_video_profile(asset)
        _set_visible(catalog)
        _sync_visible_import_names(catalog, base)
        if sum(1 for a in catalog["assets"] if a.get("builtin") or a.get("sources")) > MAX_VISIBLE:
            warnings.append("visible menu capacity 100 reached; admitted imports remain hidden")
        profile_warnings = [f"{asset['name']}: {warning}" for asset in catalog["assets"]
                            for warning in asset.get("video_profile_warnings", [])]
        warnings.extend(profile_warnings)
        if catalog.get("display_order") is not None:
            catalog["display_order"] = normalize_order(catalog)
        if _effective(catalog) != before: catalog["generation"] += 1
        _publish_catalog(catalog, base)
        visible_count = sum(1 for a in catalog["assets"] if a.get("visible"))
        capacity = visible_count >= MAX_VISIBLE
        for volume, root in (("internal", internal_root), ("sd", sd_root)):
            if not volumes[volume]["mounted"]: continue
            report_error = _write_report(Path(root) / "LUT", _report_text(visible_count, successful[volume], errors, capacity, profile_warnings))
            if report_error: warnings.append(f"{volume}: {report_error}")
        return _status(base, "ready", catalog["generation"], request_token, errors, warnings, volumes, started, catalog)
    finally:
        _unlock(fd)
        os.close(fd)


def _status(base: str, state: str, generation: int, token: int, errors: list[str], warnings: list[str],
            volumes: dict[str, Any], started: int, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    visible = sum(1 for a in (catalog or {}).get("assets", []) if a.get("visible"))
    value = {"schema": 1, "state": state, "generation": generation, "request_token": token,
             "visible_count": visible, "invalid_count": len(errors), "errors": errors, "warnings": warnings,
             "started_ns": started, "completed_ns": time.monotonic_ns(), "volumes": volumes}
    _atomic(_status_path(base), _json_bytes(value))
    return value


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--scan", action="store_true"); ap.add_argument("--bootstrap", action="store_true")
    ap.add_argument("--base", default=BASE); ap.add_argument("--internal", default=INTERNAL_ROOT); ap.add_argument("--sd", default=SD_ROOT)
    ap.add_argument("--allow-unmounted", action="store_true"); ap.add_argument("--request-token", type=int, default=0)
    args = ap.parse_args()
    try:
        if args.bootstrap: result = bootstrap_catalog(args.base)
        elif args.scan: result = scan_catalog(args.base, args.internal, args.sd, not args.allow_unmounted, args.request_token)
        else: ap.error("one of --scan or --bootstrap is required")
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":"))); return 0
    except Exception as exc:
        print(json.dumps({"state": "error", "error": str(exc)}, separators=(",", ":"))); return 1


if __name__ == "__main__": raise SystemExit(main())

# ---------------------------------------------------------------------------
# Workbench management operations (display order, rename, delete, builtin
# restore).  Each one takes the catalogue lock, writes one canonical JSON+bin
# translation unit and validates the result before returning.
# ---------------------------------------------------------------------------

def _with_lock(base: str, mutate: Any) -> Any:
    fd = _lock(base)
    if fd is None:
        raise RuntimeError("LUT catalog is busy; retry after the current import")
    try:
        return mutate()
    finally:
        _unlock(fd)
        os.close(fd)


def set_display_order(ids: list[int], base: str = BASE) -> dict[str, Any]:
    def mutate() -> dict[str, Any]:
        catalog = load_catalog(base)
        known = {asset["id"] for asset in catalog["assets"]}
        wanted = [int(asset_id) for asset_id in ids]
        if len(wanted) != len(known) or set(wanted) != known:
            raise ValueError("display order must list every LUT exactly once")
        catalog["display_order"] = wanted
        _serialize(catalog, base)
        return {"ok": True, "action": "order", "order": wanted,
                "generation": read_catalog(base)["generation"]}
    return _with_lock(base, mutate)


def rename_asset(asset_id: int, name: str, base: str = BASE) -> dict[str, Any]:
    wanted = _ui_name(str(name or "").strip(), int(asset_id))

    def mutate() -> dict[str, Any]:
        catalog = load_catalog(base)
        asset = next((item for item in catalog["assets"] if item["id"] == int(asset_id)), None)
        if asset is None:
            raise ValueError("unknown LUT id")
        asset["display_name"] = wanted
        _serialize(catalog, base)
        return {"ok": True, "action": "rename", "id": int(asset_id),
                "display_name": wanted, "generation": read_catalog(base)["generation"]}
    return _with_lock(base, mutate)


def delete_asset(asset_id: int, base: str = BASE) -> dict[str, Any]:
    def mutate() -> dict[str, Any]:
        catalog = load_catalog(base)
        asset = next((item for item in catalog["assets"] if item["id"] == int(asset_id)), None)
        if asset is None:
            raise ValueError("unknown LUT id")
        if asset.get("builtin"):
            raise ValueError("builtin LUT cannot be deleted")
        moved: list[str] = []
        for alias in asset.get("sources", []):
            source = Path(alias["path"])
            if not source.is_file():
                continue
            removed = source.parent / ".a5-luts-removed"
            removed.mkdir(mode=0o700, exist_ok=True)
            target = removed / source.name
            stem, suffix = target.stem, target.suffix
            counter = 1
            while target.exists():
                target = removed / f"{stem}-{counter}{suffix}"
                counter += 1
            os.replace(source, target)
            moved.append(str(target))
        blob = Path(catalog["cache_root"]) / (asset["sha256"] + ".a5lt")
        try:
            if blob.is_file(): blob.unlink()
        except OSError:
            pass
        catalog["assets"] = [item for item in catalog["assets"] if item["id"] != int(asset_id)]
        if catalog.get("display_order") is not None:
            catalog["display_order"] = [item for item in catalog["display_order"] if item != int(asset_id)]
        _serialize(catalog, base)
        return {"ok": True, "action": "delete", "id": int(asset_id), "moved": moved,
                "generation": read_catalog(base)["generation"]}
    return _with_lock(base, mutate)


def restore_builtins(asset_dir: str | Path, base: str = BASE) -> dict[str, Any]:
    """Reinstall the four shipped master looks and their display labels."""
    source = Path(asset_dir)
    labels = json.loads((source / "builtin-labels.json").read_text(encoding="utf-8"))
    for asset_id, name, leaf in BUILTINS:
        blob = source / (leaf + ".a5lt")
        if not blob.is_file():
            raise ValueError(f"missing builtin master: {leaf}.a5lt")
        sha = _sha_file(str(blob))
        if labels.get(str(asset_id), {}).get("sha256") != sha:
            raise ValueError(f"builtin master hash mismatch: {leaf}")
    def mutate() -> dict[str, Any]:
        target = Path(base) / "photo-luts"
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for asset_id, name, leaf in BUILTINS:
            _atomic(target / (leaf + ".a5lt"), (source / (leaf + ".a5lt")).read_bytes())
        _atomic(Path(base) / "builtin-labels.json", (source / "builtin-labels.json").read_bytes())
        catalog = _raw_catalog(base)
        reconcile_builtins(catalog, base)
        _serialize(catalog, base)
        return {"ok": True, "action": "restore-builtins",
                "labels": {str(aid): labels[str(aid)]["name"] for aid, _, _ in BUILTINS},
                "generation": read_catalog(base)["generation"]}
    return _with_lock(base, mutate)
