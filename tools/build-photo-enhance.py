#!/usr/bin/env python3
"""Build one signed-candidate photo-enhance capability archive.

This is the single-package counterpart to tools/build.py for the 0.4.14 DNG
2x change.  It compiles the preloads with the pinned Zig toolchain, assembles
the versioned PHOTO layout, and writes an unsigned archive; sign it with
tools/sign-capability.mjs before distribution.
"""
import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "foundation/host"))
from file_transaction import File  # noqa: E402
from packages import (  # noqa: E402
    PHOTO_BINARIES, PHOTO_FILES, PROFILE, build_archive, layout_for,
)


def run(command, **kwargs):
    subprocess.run(command, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.4.14")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/photo-enhance-0.4.14")
    parser.add_argument("--zig", default=os.environ.get("ZIG", "zig"))
    args = parser.parse_args()
    source = ROOT / "capabilities/photo-enhance"
    standalone = source / "standalone_2x"
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="a5-photo-build-") as folder:
        binaries = Path(folder)
        env = {**os.environ, "ZIG": args.zig, "A5_STRIP_DEBUG": "1"}
        run(["bash", str(standalone / "build.sh"), str(binaries)], env=env)
        run(["bash", str(standalone / "startup_ready/build.sh"),
             str(binaries / "qmmf_recorder_ready")], env=env)
        layout = layout_for("photo-enhance", args.version)
        entries = {}
        for path, mode in layout.items():
            name = Path(path).name
            if name in PHOTO_FILES:
                entries[path] = File((source / PHOTO_FILES[name]).read_bytes(), mode)
            elif name == "preview-detail.enabled":
                entries[path] = File(b"a5-preview-detail-v1\n", mode)
            elif name in PHOTO_BINARIES:
                entries[path] = File((binaries / name).read_bytes(), mode)
            else:
                raise SystemExit(f"unsupported photo layout entry: {name}")
        archive = args.output / f"a5-photo-enhance-{args.version}-{PROFILE}.tar.gz"
        manifest = build_archive(archive, "photo-enhance", args.version, entries)
        print(f"archive={archive}")
        print(f"sha256={hashlib.sha256(archive.read_bytes()).hexdigest()}")
        print(f"bytes={archive.stat().st_size}")
        print(f"version={manifest['version']} requires={manifest['requires']}")


if __name__ == "__main__":
    main()
