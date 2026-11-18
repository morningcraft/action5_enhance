#!/usr/bin/env python3
"""Save one active Action 5 Pro GUI layer as a PNG over USB."""

import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib


DISPLAY_SIZE = {"rear": (400, 712), "front": (342, 342)}
CAPTURE_PROGRAM = "/data/local/a5-2x/a5CLI/c5_screen_capture"
IDENTITY_COMMAND = (
    "id -u; getprop ro.product.name; uname -m; uname -r; "
    "sed -n 's/^VERSION_ID=//p' /etc/os-release"
)


def adb_run(adb, *args):
    result = subprocess.run(
        [adb, *args], capture_output=True, timeout=12, env={**os.environ, "ADB_LIBUSB": "0"}
    )
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise RuntimeError(detail[-500:] or f"ADB returned {result.returncode}")
    return result.stdout


def target_profile():
    here = Path(__file__).resolve().parent
    profile = here / "open_tool" / "profile.json"
    if not profile.is_file():
        profile = here.parent / "open_tool" / "profile.json"
    return json.loads(profile.read_text(encoding="utf-8"))


def validate_target(adb, transport, usb, profile):
    expected = {f"transport_id:{transport}", f"usb:{usb}", f"product:{profile['model']}"}
    rows = [line.split() for line in adb_run(adb, "devices", "-l").decode().splitlines()]
    targets = [row for row in rows if row[1:2] == ["device"] and expected.issubset(row[2:])]
    if len(targets) != 1:
        raise RuntimeError("The requested USB location, transport and Action 5 Pro did not match.")

    identity = adb_run(adb, "-t", transport, "shell", "-T", IDENTITY_COMMAND).decode().splitlines()
    if identity != ["0", *(profile[key] for key in ("model", "architecture", "kernel", "os"))]:
        raise RuntimeError("The selected camera does not match the supported rooted profile.")


def png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def encode_capture(display, capture):
    width, height = DISPLAY_SIZE[display]
    expected = f"A5GUI1 {display} {width} {height}\n".encode("ascii")
    if not capture.startswith(expected) or len(capture) != len(expected) + width * height * 4:
        raise ValueError("The camera returned an incomplete or unsupported GUI image.")

    pixels = memoryview(capture)[len(expected):]
    # DRM scans out the rear and front layers in opposite portrait orientations.
    # Export their visible, unpadded regions in the camera's landscape orientation.
    stride = 1 + height * 4
    scanlines = bytearray(width * stride)
    rear = display == "rear"
    for row in range(width):
        source_x = width - 1 - row if rear else row
        offset = row * stride + 1
        for column in range(height):
            source_y = column if rear else height - 1 - column
            index = (source_y * width + source_x) * 4
            blue, green, red, alpha = pixels[index:index + 4]
            if alpha:
                # The compositor supplies premultiplied BGRA. PNG expects straight alpha.
                scanlines[offset] = min(255, (red * 255 + alpha // 2) // alpha)
                scanlines[offset + 1] = min(255, (green * 255 + alpha // 2) // alpha)
                scanlines[offset + 2] = min(255, (blue * 255 + alpha // 2) // alpha)
                scanlines[offset + 3] = alpha
            offset += 4

    header = struct.pack(">IIBBBBB", height, width, 8, 6, 0, 0, 0)
    description = f"Description\0Action 5 Pro {display} active GUI layer".encode("ascii")
    return b"".join((
        b"\x89PNG\r\n\x1a\n",
        png_chunk(b"IHDR", header),
        png_chunk(b"tEXt", description),
        png_chunk(b"IDAT", zlib.compress(scanlines)),
        png_chunk(b"IEND", b""),
    ))


def save_new_png(output, png):
    # Publish the complete file without replacing a file created by a concurrent process.
    temporary = tempfile.NamedTemporaryFile(dir=output.parent, prefix=".a5-screen-", delete=False)
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(png)
        os.link(temporary_path, output)
    finally:
        temporary_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb", help="ADB executable path")
    parser.add_argument("--transport", required=True, help="Transport ID from adb devices -l")
    parser.add_argument("--usb", required=True, help="USB location from adb devices -l")
    parser.add_argument("--display", required=True, choices=DISPLAY_SIZE)
    parser.add_argument("--output", required=True, type=Path, help="New PNG path on this computer")
    args = parser.parse_args()
    if not re.fullmatch(r"[1-9][0-9]*", args.transport) or not re.fullmatch(r"[A-Za-z0-9.:_-]+", args.usb):
        parser.error("Specify an exact transport ID and USB location from adb devices -l.")
    if args.output.suffix.lower() != ".png":
        parser.error("The output path must end in .png.")

    try:
        if os.path.lexists(args.output):
            raise FileExistsError(f"The output already exists: {args.output}")
        if not args.output.parent.is_dir():
            raise FileNotFoundError(f"The output folder does not exist: {args.output.parent}")
        validate_target(args.adb, args.transport, args.usb, target_profile())
        frame = adb_run(args.adb, "-t", args.transport, "shell", "-T", CAPTURE_PROGRAM, args.display)
        save_new_png(args.output, encode_capture(args.display, frame))
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"ScreenView: {error}\n")
    print(f"Saved {args.display} GUI layer to {args.output}")


if __name__ == "__main__":
    main()
