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
from datetime import datetime, timedelta, timezone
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
    parser.add_argument("--expires-days", type=int, default=30)
    parser.add_argument("--github-repo", default=None, help="owner/repo for GitHub Release asset URLs")
    parser.add_argument("--release-tag", default=None, help="release tag, e.g. v0.5.0")
    parser.add_argument("--mirror-base", default=None, help="legacy optional R2 mirror base URL")
    parser.add_argument("--cloudflare-base", default="https://download.morningcraft.cc/action_enhance",
                        help="Cloudflare/R2 base for per-extension versioned paths")
    parser.add_argument("--github-extension-tag-template", default="ext-{id}-v{version}",
                        help="independent GitHub release tag for each extension; set empty to disable")
    parser.add_argument("--include-default", action="store_true", help="include bundled default packages (not importable online)")
    args = parser.parse_args()
    if args.expires_days < 1 or args.expires_days > 365:
        raise SystemExit("expires-days must be 1..365")
    if (args.github_repo is None) != (args.release_tag is None):
        raise SystemExit("--github-repo and --release-tag must be provided together")
    if args.mirror_base and not args.github_repo:
        raise SystemExit("--mirror-base requires --github-repo/--release-tag")

    build = json.loads((args.bundles / "build.json").read_text())
    profile = build.get("profile")
    if not isinstance(profile, str) or not profile:
        raise SystemExit("build.json has no profile")
    args.output.mkdir(parents=True, exist_ok=True)
    package_dir = args.output / "packages"
    package_dir.mkdir(parents=True, exist_ok=True)

    candidates = []
    # foundation/a5CLI are bundled defaults, not online-importable optional
    # capabilities. The normal catalog must contain only optional packages;
    # --include-default is for explicit offline/fixture testing only.
    if args.include_default:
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
        if args.github_repo:
            urls = [f"https://github.com/{args.github_repo}/releases/download/{args.release_tag}/{source.name}"]
            if args.github_extension_tag_template:
                tag = args.github_extension_tag_template.format(id=package_id, version=manifest["version"])
                urls.append(f"https://github.com/{args.github_repo}/releases/download/{tag}/{source.name}")
            if args.mirror_base:
                urls.append(f"{args.mirror_base.rstrip('/')}/{source.name}")
            if args.cloudflare_base:
                base = args.cloudflare_base.rstrip('/')
                urls.append(f"{base}/extensions/{package_id}/{manifest['version']}/{source.name}")
            if signature is None:
                raise SystemExit(f"online package has no signature: {source.name}")
        else:
            urls = [f"packages/{source.name}"]
        packages.append({
            "id": package_id,
            "version": manifest["version"],
            "requires": manifest.get("requires", {}),
            "url": urls[0],
            "urls": urls,
            "sha256": sha,
            "signature": signature,
            "size": source.stat().st_size,
        })

    generated_at = args.generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    generated = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    expires_at = (generated + timedelta(days=args.expires_days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    catalog = {
        "schema": 1,
        "profile": profile,
        "generated_at": generated_at,
        "expires_at": expires_at,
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
