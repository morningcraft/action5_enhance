"""Bounded, metadata-only input colour-profile recognition for CUBE files.

This intentionally does not parse CUBE numbers, DOMAIN directives, filenames, or
TITLEs.  A profile is admitted only when an author/user supplied an unambiguous
metadata marker; a safe default here is ``unknown``, never Rec.709.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

MAX_HEADER_BYTES = 64 * 1024
MAX_SIDECAR_BYTES = 16 * 1024
SCHEMA = "a5-lut-info-v1"
PROFILES = frozenset(("standard_rgb", "dji_dlog_m", "hlg", "lumix_vlog", "other_log", "unknown"))
_PROFILE_COMPATIBILITY = {
    "standard_rgb": ["standard_rgb", "standard_8bit_rgb", "standard_10bit_rgb"],
    "dji_dlog_m": ["dji_dlog_m"], "hlg": ["hlg"],
    "lumix_vlog": ["lumix_vlog"], "other_log": ["other_log"], "unknown": [],
}


def _signature(st: os.stat_result) -> tuple[int, int, int, int, int]:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _open_regular(path: str) -> tuple[int, os.stat_result]:
    before = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("not a regular file")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    opened = os.fstat(fd)
    if not stat.S_ISREG(opened.st_mode) or _signature(opened) != _signature(before):
        os.close(fd)
        raise ValueError("file changed before reading")
    return fd, opened


def _read_limited(path: str, limit: int, *, header_only: bool = False) -> tuple[bytes, tuple[int, int, int, int, int], bool]:
    fd, before = _open_regular(path)
    try:
        chunks: list[bytes] = []
        total = 0
        stopped_at_data = False
        while total < limit:
            chunk = os.read(fd, min(4096, limit - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if header_only and b"\n" in chunk:
                joined = b"".join(chunks)
                # CUBE numerical rows begin with three numeric tokens.  Stop
                # before consuming arbitrary LUT payload, even under the cap.
                offset = 0
                for line in joined.splitlines(keepends=True):
                    text = line.decode("utf-8-sig", "replace").split("#", 1)[0].strip()
                    fields = text.split()
                    try:
                        data_row = len(fields) == 3 and all(float(v) == float(v) for v in fields)
                    except ValueError:
                        data_row = False
                    if data_row:
                        chunks = [joined[:offset]]
                        stopped_at_data = True
                        break
                    offset += len(line)
                if stopped_at_data:
                    break
        after = os.fstat(fd)
        if _signature(after) != _signature(before):
            raise ValueError("file changed while reading")
        # A full cap is not evidence that the next bytes are safe to ignore.
        return b"".join(chunks), _signature(before), total >= limit and not stopped_at_data
    finally:
        os.close(fd)


def _sidecar_path(cube_path: str) -> str:
    return str(Path(cube_path).with_suffix(".lut.json"))


def _sidecar_profile(cube_path: str) -> tuple[str | None, dict[str, Any] | None, list[str]]:
    path = _sidecar_path(cube_path)
    if not os.path.lexists(path):
        return None, None, []
    evidence: dict[str, Any] = {"kind": "sidecar", "path": path}
    try:
        raw, signature, capped = _read_limited(path, MAX_SIDECAR_BYTES)
        evidence["signature"] = list(signature)
        if capped:
            raise ValueError("sidecar exceeds 16KiB")
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict) or value.get("schema") != SCHEMA:
            raise ValueError("sidecar schema must be a5-lut-info-v1")
        profile = value.get("input_profile")
        if not isinstance(profile, str) or profile not in PROFILES:
            raise ValueError("sidecar input_profile is invalid")
        return profile, evidence, []
    except (OSError, ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        # lstat remains useful for cache invalidation even when the payload is
        # half-written or otherwise unreadable.
        try: evidence.setdefault("signature", list(_signature(os.stat(path, follow_symlinks=False))))
        except OSError: pass
        return "unknown", evidence, [f"invalid sidecar: {exc}"]


def _comment_markers(header: bytes) -> tuple[set[str], set[str], str | None, list[str]]:
    explicit: set[str] = set()
    hints: set[str] = set()
    base_style: str | None = None
    warnings: list[str] = []
    for raw in header.decode("utf-8-sig", "replace").splitlines():
        stripped = raw.lstrip()
        upper = stripped.upper()
        is_comment = upper.startswith("#")
        if is_comment and "# A5_INPUT_PROFILE:" in upper:
            token = upper.split("# A5_INPUT_PROFILE:", 1)[1].strip().split()[0] if upper.split("# A5_INPUT_PROFILE:", 1)[1].strip() else ""
            profile = token.lower()
            if profile in PROFILES: explicit.add(profile)
            else: warnings.append("invalid explicit A5_INPUT_PROFILE marker")
        if is_comment and "#LUMIXPHOTOSTYLE VLOG" in upper:
            hints.add("lumix_vlog")
        # A TITLE may explicitly state a source-to-709 direction; ordinary
        # TITLE/filename content is never profile evidence.
        directional = is_comment or upper.startswith("TITLE ")
        if directional and ("D-LOG M TO REC.709" in upper or "DLOG M TO REC.709" in upper):
            hints.add("dji_dlog_m")
        if is_comment and "V-LOG" in upper and ("INPUT" in upper or " TO REC.709" in upper or " TO REC709" in upper):
            hints.add("lumix_vlog")
        if is_comment and any(word in upper for word in ("S-LOG", "LOGC", "LOG C")) and ("INPUT" in upper or " TO REC.709" in upper or " TO REC709" in upper):
            hints.add("other_log")
        # CUBE headers from the actual exporters use e.g. "# Color profile:
        # C:\\...\\sRGB Color Space Profile.icm".  It describes source input
        # unless explicitly labelled Output; output target names are not input
        # evidence and must not turn an unknown LUT into standard RGB.
        icc_label = any(label in upper for label in ("ICC_PROFILE", "COLOR PROFILE", "INPUT COLOR PROFILE", "INPUTCOLORSPACE"))
        if is_comment and icc_label and "OUTPUT" not in upper and ("SRGB" in upper or "REC.709" in upper or "REC709" in upper):
            hints.add("standard_rgb")
        if is_comment and "BASE_STYLE:" in upper:
            candidate = raw.split(":", 1)[1].strip()
            if candidate: base_style = candidate
        # STD/NAT are useful labels but do not prove an input transfer curve.
        if base_style is None and ("LUMIXPHOTOSTYLE STD" in upper or "LUMIXPHOTOSTYLE NAT" in upper):
            base_style = "STD" if " STD" in upper else "NAT"
    return explicit, hints, base_style, warnings


def _metadata_signature(cube_signature: tuple[int, ...] | None, sidecar: dict[str, Any] | None,
                        profile: str, evidence: list[dict[str, Any]]) -> str:
    material = {"cube_signature": list(cube_signature or ()), "sidecar": sidecar,
                "profile": profile, "evidence": evidence}
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inspect_profile(cube_path: str, expected_signature: Any = None, trusted_profile: str | None = None) -> dict[str, Any]:
    """Return conservative input metadata without changing or parsing CUBE pixels."""
    warnings: list[str] = []
    evidence: list[dict[str, Any]] = []
    profile = "unknown"
    base_style: str | None = None
    cube_signature: tuple[int, int, int, int, int] | None = None
    sidecar_profile, sidecar_evidence, sidecar_warnings = _sidecar_profile(cube_path)
    warnings.extend(sidecar_warnings)
    if sidecar_evidence:
        evidence.append(sidecar_evidence)
    cube_readable = False
    intrinsic_invalid = False
    try:
        header, cube_signature, capped = _read_limited(cube_path, MAX_HEADER_BYTES, header_only=True)
        cube_readable = True
        explicit, hints, base_style, marker_warnings = _comment_markers(header)
        warnings.extend(marker_warnings)
        if capped:
            warnings.append("CUBE header exceeds 64KiB; profile left unknown")
            intrinsic_invalid = True
        elif len(explicit) > 1 or len(hints) > 1 or (explicit and hints and explicit != hints):
            warnings.append("conflicting CUBE input-profile markers")
            intrinsic_invalid = True
        elif marker_warnings:
            intrinsic_invalid = True
        elif explicit:
            profile = next(iter(explicit))
            evidence.append({"kind": "explicit_cube_comment", "profile": profile})
        elif trusted_profile is not None:
            if isinstance(trusted_profile, str) and trusted_profile in PROFILES:
                profile = trusted_profile
                evidence.append({"kind": "trusted_profile", "profile": profile})
            else:
                warnings.append("trusted_profile is invalid")
                intrinsic_invalid = True
        elif hints:
            profile = next(iter(hints))
            evidence.append({"kind": "cube_comment", "profile": profile})
    except (OSError, ValueError) as exc:
        warnings.append(f"cannot read CUBE metadata: {exc}")
    # A missing/unsafe CUBE cannot be made safe by an adjacent sidecar or an
    # external trust assertion.  Sidecar remains highest only for a readable,
    # stable source file.
    if not cube_readable or intrinsic_invalid:
        profile = "unknown"
    elif sidecar_profile is not None:
        profile = sidecar_profile
        if sidecar_profile != "unknown":
            evidence.append({"kind": "sidecar_profile", "profile": profile})
    metadata_signature = _metadata_signature(cube_signature, sidecar_evidence, profile, evidence)
    expected_file_signature = (isinstance(expected_signature, (tuple, list)) and len(expected_signature) == 5 and
                               all(type(v) is int for v in expected_signature))
    matches = (list(expected_signature) == list(cube_signature or ())) if expected_file_signature else expected_signature == metadata_signature
    if expected_signature is not None and not matches:
        warnings.append("metadata signature differs from expected signature")
        profile = "unknown"
        metadata_signature = _metadata_signature(cube_signature, sidecar_evidence, profile, evidence)
    return {"profile": profile, "compatibility": list(_PROFILE_COMPATIBILITY[profile]),
            "evidence": evidence, "base_style": base_style, "warnings": warnings,
            "signature": list(cube_signature) if cube_signature else None,
            "metadata_signature": metadata_signature}
