#!/usr/bin/env python3
"""Strict .cube -> A5LT compiler.  A5LT intentionally contains no source text."""
import argparse
import hashlib
import json
import math
import os
import stat
import struct
import sys

HEADER = struct.Struct("<4sIII6f")
MAX_SOURCE_BYTES = 32 * 1024 * 1024


def fail(msg):
    raise ValueError(msg)


def number(token, where):
    try:
        value = float(token)
    except ValueError:
        fail(f"{where}: invalid float")
    if not math.isfinite(value):
        fail(f"{where}: non-finite float")
    return value


def load_cube(filename, max_bytes=MAX_SOURCE_BYTES):
    size = None
    domain_min, domain_max = [0.0] * 3, [1.0] * 3
    vals = []
    try:
        fd = os.open(filename, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode): fail("read: not a regular file")
            if before.st_size > max_bytes: fail("read: exceeds size limit")
            chunks, remaining = [], max_bytes + 1
            while remaining:
                chunk = os.read(fd, min(1024 * 1024, remaining))
                if not chunk: break
                chunks.append(chunk); remaining -= len(chunk)
            if remaining == 0: fail("read: exceeds size limit")
            after = os.fstat(fd)
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                fail("read: source changed while reading")
            raw = b"".join(chunks)
            if raw.startswith(b"\xef\xbb\xbf"): raw = raw[3:]
            lines = raw.splitlines()
        finally: os.close(fd)
    except OSError as exc: fail(f"read: {exc}")
    domain_seen = {b"DOMAIN_MIN": False, b"DOMAIN_MAX": False}
    input_range = None
    for lineno, raw in enumerate(lines, 1):
        line = raw.split(b"#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        key = parts[0].upper()
        if key == b"TITLE":
            if len(parts) < 2:
                fail(f"line {lineno}: TITLE needs value")
            continue
        if key == b"LUT_3D_SIZE":
            if len(parts) != 2 or size is not None:
                fail(f"line {lineno}: invalid/duplicate LUT_3D_SIZE")
            try:
                size = int(parts[1], 10)
            except ValueError:
                fail(f"line {lineno}: invalid LUT_3D_SIZE")
            if not 2 <= size <= 65:
                fail(f"line {lineno}: LUT_3D_SIZE must be 2..65")
            continue
        if key in (b"DOMAIN_MIN", b"DOMAIN_MAX"):
            if len(parts) != 4 or domain_seen[key]:
                fail(f"line {lineno}: {key} needs exactly 3 values")
            values = [number(x, f"line {lineno}") for x in parts[1:]]
            if key == b"DOMAIN_MIN":
                domain_min = values
            else:
                domain_max = values
            domain_seen[key] = True
            continue
        if key == b"LUT_3D_INPUT_RANGE":
            if len(parts) != 3 or input_range is not None: fail(f"line {lineno}: invalid/duplicate LUT_3D_INPUT_RANGE")
            lo, hi = number(parts[1], f"line {lineno}"), number(parts[2], f"line {lineno}")
            if lo >= hi: fail(f"line {lineno}: invalid LUT_3D_INPUT_RANGE")
            input_range = (lo, hi)
            continue
        # A data line has no directive; directives and malformed data are rejected.
        if len(parts) != 3:
            fail(f"line {lineno}: unknown directive or malformed data")
        vals.extend(number(x, f"line {lineno}") for x in parts)
    if size is None:
        fail("missing LUT_3D_SIZE")
    if input_range is not None:
        wanted_min, wanted_max = [input_range[0]] * 3, [input_range[1]] * 3
        if ((domain_seen[b"DOMAIN_MIN"] and domain_min != wanted_min) or
                (domain_seen[b"DOMAIN_MAX"] and domain_max != wanted_max)):
            fail("conflicting DOMAIN and LUT_3D_INPUT_RANGE")
        domain_min, domain_max = wanted_min, wanted_max
    if any(a >= b for a, b in zip(domain_min, domain_max)):
        fail("DOMAIN_MIN must be less than DOMAIN_MAX")
    expected = size ** 3 * 3
    if len(vals) != expected:
        fail(f"data values {len(vals)//3} != {size}^3")
    return size, domain_min, domain_max, vals


def compile_blob(filename, max_bytes=MAX_SOURCE_BYTES):
    """Return immutable A5LT bytes and small parse metadata; does not write."""
    n, lo, hi, vals = load_cube(filename, max_bytes=max_bytes)
    header = HEADER.pack(b"A5LT", 1, n, 0, *(lo + hi))
    stored_domain = HEADER.unpack(header)[4:]
    if (any(not math.isfinite(value) for value in stored_domain) or
            any(stored_domain[index] >= stored_domain[index + 3] for index in range(3))):
        fail("DOMAIN cannot be represented as finite float32 range")
    blob = header + struct.pack("<%df" % len(vals), *vals)
    return blob, {"size": n, "domain": [lo, hi]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    args = ap.parse_args()
    try:
        blob, metadata = compile_blob(args.input)
        # Do not overwrite a pre-existing LUT artifact accidentally.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        flags |= getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(args.output, flags, 0o600)
        try:
            offset = 0
            while offset < len(blob):
                wrote = os.write(fd, blob[offset:])
                if wrote <= 0:
                    raise OSError("short write")
                offset += wrote
            os.fsync(fd)
        finally:
            os.close(fd)
        print(json.dumps({"size": metadata["size"], "domain": metadata["domain"],
                          "hash": hashlib.sha256(blob).hexdigest()}, separators=(",", ":")))
    except (ValueError, OSError) as exc:
        # A5LT is only ever created with O_EXCL in this invocation; remove a
        # partial file, but never touch an older caller-owned destination.
        if 'fd' in locals():
            try: os.unlink(args.output)
            except OSError: pass
        print(f"compile_cube: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
