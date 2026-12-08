#!/usr/bin/env python3
"""Build the 0.5.x GitHub Release asset set: optional packages + signed catalog."""
import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="release tag, e.g. v0.5.0")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bundles", type=Path, default=ROOT / "dist/workbench-acceptance")
    parser.add_argument("--private-key", type=Path, required=True)
    parser.add_argument("--public-key", type=Path, default=ROOT / "workbench/capability-release-public.pem")
    parser.add_argument("--github-repo", default="morningcraft/action5_enhance")
    parser.add_argument("--mirror-base", default=None)
    parser.add_argument("--cloudflare-base", default="https://download.morningcraft.cc/action_enhance",
                        help="Cloudflare/R2 base for per-extension paths")
    parser.add_argument("--apk", type=Path, action="append", default=[])
    parser.add_argument("--dmg", type=Path, action="append", default=[])
    parser.add_argument("--expires-days", type=int, default=30)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise SystemExit(f"output already exists: {out}")
    out.mkdir(parents=True)
    command = [
        sys.executable, str(ROOT / "tools/build-cloud-catalog.py"),
        "--bundles", str(args.bundles),
        "--output", str(out),
        "--private-key", str(args.private_key),
        "--public-key", str(args.public_key),
        "--github-repo", args.github_repo,
        "--release-tag", args.tag,
        "--expires-days", str(args.expires_days),
    ]
    if args.mirror_base:
        command += ["--mirror-base", args.mirror_base]
    if args.cloudflare_base:
        command += ["--cloudflare-base", args.cloudflare_base]
    subprocess.run(command, check=True)
    for source in [*args.apk, *args.dmg]:
        source = source.resolve()
        if not source.is_file():
            raise SystemExit(f"missing release artifact: {source}")
        shutil.copyfile(source, out / source.name)
    files = sorted(path for path in out.rglob("*") if path.is_file() and path.name != "SHA256SUMS")
    checksums = out / f"SHA256SUMS-{args.tag.lstrip('v')}.txt"
    checksums.write_text("".join(f"{digest(path)}  {path.relative_to(out)}\n" for path in files))
    print(f"release_dir={out}")
    for path in [*files, checksums]:
        print(f"sha256={digest(path)}  {path.relative_to(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
