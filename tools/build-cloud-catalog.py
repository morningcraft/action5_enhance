#!/usr/bin/env python3
"""Build one signed protocol-2 cloud capability catalog.

The output layout is intentionally boring and static:

  <output>/catalog.json
  <output>/catalog.json.sig
  <output>/packages/<archive>.tar.gz
  <output>/packages/<archive>.tar.gz.sig

The catalog is the only mutable document; packages are immutable versioned
files.  The same Ed25519 project key signs both the catalog and optional
packages.
"""
import argparse
import base64
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "foundation/host"))
from packages import load_archive  # noqa: E402


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundles", type=Path, default=ROOT / "dist/workbench-acceptance")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--private-key", type=Path, required=True)
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument("--generated-at", default=None)
    args = parser.parse_args()

    build = json.loads((args.bundles / "build.json").read_text())
    profile = build.get("profile")
    if not isinstance(profile, str) or not profile:
        raise SystemExit("build.json has no profile")
    args.output.mkdir(parents=True, exist_ok=True)
    package_dir = args.output / "packages"
    package_dir.mkdir(parents=True, exist_ok=True)

    candidates = []
    for name in build.get("artifacts", {}):
        path = args.bundles / name
        if path.is_file():
            candidates.append(path)
    optional = args.bundles / "optional"
    if optional.is_dir():
        candidates.extend(sorted(optional.glob("*.tar.gz")))

    packages = []
    seen = set()
    for source in sorted(candidates, key=lambda p: p.name):
        manifest, _ = load_archive(source)
        package_id = manifest["id"]
        if package_id in seen:
            raise SystemExit(f"duplicate package id: {package_id}")
        seen.add(package_id)
        sha = digest(source)
        signature_file = source.with_name(source.name + ".sig")
        signature = None
        if signature_file.is_file():
            signature = base64.b64encode(signature_file.read_bytes()).decode("ascii")
        target = package_dir / source.name
        shutil.copyfile(source, target)
        if signature_file.is_file():
            shutil.copyfile(signature_file, package_dir / (source.name + ".sig"))
        packages.append({
            "id": package_id,
            "version": manifest["version"],
            "requires": manifest.get("requires", {}),
            "url": f"packages/{source.name}",
            "sha256": sha,
            "signature": signature,
            "size": source.stat().st_size,
        })

    generated_at = args.generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    catalog = {
        "schema": 1,
        "profile": profile,
        "generated_at": generated_at,
        "packages": packages,
    }
    catalog_path = args.output / "catalog.json"
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    signature_path = args.output / "catalog.json.sig"
    subprocess.run([
        "node", str(ROOT / "tools/sign-capability.mjs"),
        str(catalog_path), str(args.private_key), str(signature_path),
    ], check=True)
    subprocess.run([
        "node", str(ROOT / "tools/verify-capability.mjs"),
        str(catalog_path), str(args.public_key), str(signature_path),
    ], check=True)
    print(json.dumps({
        "catalog": str(catalog_path),
        "signature": str(signature_path),
        "sha256": digest(catalog_path),
        "packages": len(packages),
        "profile": profile,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
