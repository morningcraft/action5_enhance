#!/usr/bin/env python3
"""Build a zero-install portable macOS candidate for the Action 5 Workbench.

The input is one already verified local candidate directory (for example
``dist/m6/Action5-1.0.0-rc.5``) plus the old portable runtime directory that
contains a bundled Node.js, a bundled CPython with ``pyusb``/``edlclient`` and
``libusb``.  The output is a *new* directory (default
``dist/portable/<version>``) holding:

* a byte-identical copy of the verified candidate under ``candidate/``;
* ``Action5-Workbench-<version>-macOS-Portable.zip`` (Workbench tree plus
  ``runtime/node``, ``runtime/python``, ``runtime/site-packages``,
  ``runtime/lib`` and ``platform-tools/adb``);
* ``Action5-Workbench-<version>-macOS-Portable.dmg`` with an ``.app`` shell;
* ``portable-inventory.json`` (file/sha256/source/license pointers),
  ``portable-build.json``, ``portable-smoke.json``, ``THIRD_PARTY_PORTABLE.md``,
  ``README-PORTABLE.md`` and ``SHA256SUMS``.

The verified four camera packages and the signed ``release.json`` are never
modified.  The portable outer artifacts are new files in a new directory, so
the rc.5 candidate itself stays frozen.  No network access, no USB access and
no camera access is performed by this script.

Usage::

    python3 tools/build-portable.py \
        --candidate dist/m6/Action5-1.0.0-rc.5 \
        --runtime-dir "/path/to/old/runtime" \
        --output dist/portable/1.0.0-rc.5 --smoke

Use ``--self-check`` to validate the inputs and print the resolved runtime
versions without writing an output directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LICENSE_DIR = ROOT / "third_party" / "portable"
SCHEMA = 1
ZIP_DATE = (2026, 11, 19, 0, 0, 0)
CLEAN_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
IGNORE_NAMES = (".DS_Store",)
SITE_PACKAGES = "runtime/site-packages"
WORKBENCH_ROOT_NAME = "Action5-Workbench"
# Upstream components bundled into the portable candidate.  ``text`` is looked
# up in --license-dir; when absent the table records the pointer and marks the
# text as not bundled instead of failing the build.
LICENSES = (
    {
        "key": "node",
        "name": "Node.js",
        "id": "MIT",
        "upstream": "https://nodejs.org/en/about/previous-releases",
        "text": "NODE-LICENSE.txt",
        "in_tree": "runtime/node/LICENSE",
    },
    {
        "key": "python",
        "name": "CPython (python-build-standalone)",
        "id": "PSF-2.0",
        "upstream": "https://github.com/astral-sh/python-build-standalone",
        "text": "PYTHON-PSF-2.0.txt",
        "in_tree": "PORTABLE-LICENSES/PYTHON-PSF-2.0.txt",
    },
    {
        "key": "libusb",
        "name": "libusb",
        "id": "LGPL-2.1-or-later",
        "upstream": "https://libusb.info/",
        "text": "LIBUSB-LGPL-2.1.txt",
        "in_tree": "PORTABLE-LICENSES/LIBUSB-LGPL-2.1.txt",
    },
    {
        "key": "adb",
        "name": "Android Debug Bridge (platform-tools)",
        "id": "Apache-2.0 (platform-tools NOTICE)",
        "upstream": "https://developer.android.com/tools/releases/platform-tools",
        "text": "ANDROID-PLATFORM-TOOLS-NOTICE.txt",
        "in_tree": "PORTABLE-LICENSES/ANDROID-PLATFORM-TOOLS-NOTICE.txt",
    },
    {
        "key": "pyusb",
        "name": "PyUSB",
        "id": "BSD-3-Clause",
        "upstream": "https://github.com/pyusb/pyusb",
        "text": "PYUSB-BSD-3-CLAUSE.txt",
        "in_tree": SITE_PACKAGES + "/pyusb-1.3.1.dist-info/LICENSE",
    },
    {
        "key": "edlclient",
        "name": "edlclient (bkerler/edl)",
        "id": "GPL-3.0-or-later",
        "upstream": "https://github.com/bkerler/edl",
        "text": "EDL-GPL-3.0-OR-LATER.txt",
        "in_tree": "PORTABLE-LICENSES/EDL-GPL-3.0-OR-LATER.txt",
    },
    {
        "key": "pyserial",
        "name": "pyserial",
        "id": "BSD-3-Clause",
        "upstream": "https://github.com/pyserial/pyserial",
        "text": None,
        "in_tree": SITE_PACKAGES + "/pyserial-3.5.dist-info/METADATA",
        "metadata_only": True,
    },
    {
        "key": "colorama",
        "name": "colorama",
        "id": "BSD-3-Clause",
        "upstream": "https://github.com/tartley/colorama",
        "text": None,
        "in_tree": SITE_PACKAGES + "/colorama-0.4.6.dist-info/licenses/LICENSE.txt",
    },
    {
        "key": "docopt",
        "name": "docopt",
        "id": "MIT",
        "upstream": "https://github.com/docopt/docopt",
        "text": None,
        "in_tree": SITE_PACKAGES + "/docopt-0.6.2.dist-info/licenses/LICENSE-MIT",
    },
    {
        "key": "pycryptodome",
        "name": "PyCryptodome",
        "id": "BSD-2-Clause AND Unlicense AND MIT",
        "upstream": "https://github.com/Legrandin/pycryptodome",
        "text": None,
        "in_tree": SITE_PACKAGES + "/pycryptodome-4.5.0.dist-info/licenses/LICENSE.rst",
    },
)


class BuildError(RuntimeError):
    """A validation or packaging failure with a user-facing message."""


# ---------------------------------------------------------------------------
# small utilities


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def write(path, data, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode()
    path.write_bytes(data)
    if mode is not None:
        path.chmod(mode)
    return path


def remove_tree(path, attempts=6, delay=0.2):
    """Remove a staging tree, retrying because macOS can create .DS_Store late."""

    path = Path(path)
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(delay)
    if path.exists():
        # Last resort: clear hidden flags and try once more.
        subprocess.run(["/usr/bin/chflags", "-R", "nohidden", str(path)], capture_output=True)
        shutil.rmtree(path, ignore_errors=True)


def clean_env(home, extra=None):
    """Minimal environment used to prove the bundled runtimes need no host."""

    env = {"HOME": str(home), "PATH": CLEAN_PATH, "TMPDIR": str(home), "LANG": "C"}
    if extra:
        env.update(extra)
    return env


def run_clean(args, home, extra_env=None, timeout=60):
    env = clean_env(home, extra_env)
    try:
        result = subprocess.run(
            [str(arg) for arg in args],
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except OSError as error:
        raise BuildError("cannot execute %s: %s" % (args[0], error))
    if result.returncode:
        raise BuildError(
            "command failed (%s): %s\n%s"
            % (result.returncode, " ".join(str(a) for a in args), result.stderr.decode("utf-8", "replace")[-2000:])
        )
    return result.stdout.decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# Mach-O architecture inspection (``file``/``lipo`` need the Xcode license and
# are not available on a plain build host, so parse the headers directly).


def _cpu_name(cpu):
    if cpu & 0x01000000:
        base = cpu & 0x00FFFFFF
        return {12: "arm64", 7: "x86_64", 18: "ppc64"}.get(base, "cpu64:%d" % base)
    return {12: "arm", 7: "i386", 18: "ppc"}.get(cpu, "cpu:%d" % cpu)


def macho_archs(path):
    """Return the set of CPU architectures declared by a Mach-O image."""

    data = Path(path).read_bytes()[:8192]
    if len(data) < 8:
        return set()
    magic = data[:4]
    if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return {_cpu_name(int.from_bytes(data[4:8], "little"))}
    if magic in (b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce"):
        return {_cpu_name(int.from_bytes(data[4:8], "big"))}
    if magic == b"\xca\xfe\xba\xbe":  # FAT_MAGIC
        count = int.from_bytes(data[4:8], "big")
        return {
            _cpu_name(int.from_bytes(data[8 + index * 20 : 12 + index * 20], "big"))
            for index in range(min(count, 16))
            if 12 + index * 20 <= len(data)
        }
    if magic == b"\xca\xfe\xba\xbf":  # FAT_MAGIC_64
        count = int.from_bytes(data[4:8], "big")
        return {
            _cpu_name(int.from_bytes(data[8 + index * 32 : 12 + index * 32], "big"))
            for index in range(min(count, 16))
            if 12 + index * 32 <= len(data)
        }
    return set()


def require_arm64(path, label):
    archs = macho_archs(path)
    if "arm64" not in archs:
        raise BuildError("%s is not an arm64 binary (architectures: %s)" % (label, ", ".join(sorted(archs)) or "unknown"))
    return sorted(archs)


# ---------------------------------------------------------------------------
# candidate verification


NODE_VERIFY_JS = r"""
const crypto = require("node:crypto");
const fs = require("node:fs");
const [publicKeyPath, ...pairs] = process.argv.slice(2);
const publicKey = crypto.createPublicKey(fs.readFileSync(publicKeyPath));
const bad = [];
for (let index = 0; index < pairs.length; index += 2) {
  const data = fs.readFileSync(pairs[index]);
  const signature = fs.readFileSync(pairs[index + 1]);
  if (signature.length !== 64 || !crypto.verify(null, data, publicKey, signature)) {
    bad.push(pairs[index]);
  }
}
process.stdout.write(JSON.stringify({ ok: bad.length === 0, bad }));
process.exit(bad.length ? 1 : 0);
"""


def verify_signatures(node_bin, public_key, pairs, work_dir):
    if not pairs:
        raise BuildError("no signature pairs to verify")
    helper = Path(work_dir) / "portable-verify-signatures.cjs"
    helper.write_text(NODE_VERIFY_JS, encoding="utf-8")
    env_home = Path(work_dir)
    result = subprocess.run(
        [str(node_bin), str(helper), str(public_key)] + [str(item) for pair in pairs for item in pair],
        capture_output=True,
        timeout=120,
        env=clean_env(env_home),
    )
    if result.returncode:
        raise BuildError(
            "candidate signature verification failed: %s"
            % result.stderr.decode("utf-8", "replace")[-2000:]
        )
    payload = json.loads(result.stdout.decode("utf-8"))
    if not payload.get("ok"):
        raise BuildError("candidate signature verification failed for: %s" % payload.get("bad"))


def verified_candidate(candidate, node_bin, work_dir):
    candidate = Path(candidate)
    if not candidate.is_dir():
        raise BuildError("candidate directory not found: %s" % candidate)
    release_path = candidate / "release.json"
    signature = candidate / "release.json.sig"
    public_key = candidate / "release-public.pem"
    for path in (release_path, signature, public_key):
        if not path.is_file():
            raise BuildError("candidate is missing %s" % path.name)
    release = json.loads(release_path.read_text(encoding="utf-8"))
    version = release.get("workbench")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[0-9]+)?", version):
        raise BuildError("candidate release.json has an unexpected workbench version: %r" % (version,))
    if not release.get("artifacts") or not release.get("packages"):
        raise BuildError("candidate release.json is not a complete local candidate manifest")
    missing = []
    for name, meta in release["artifacts"].items():
        path = candidate / name
        if not path.is_file():
            missing.append(name + " (missing)")
            continue
        if path.stat().st_size != meta.get("bytes"):
            missing.append(name + " (size differs)")
            continue
        if sha256_file(path) != meta.get("sha256"):
            missing.append(name + " (sha256 differs)")
    if missing:
        raise BuildError("candidate artifacts do not match release.json: " + ", ".join(missing[:8]))
    workbench_zip = None
    package_pairs = []
    for name in release["artifacts"]:
        if re.fullmatch(r"Action5-Workbench-.*-macOS\.zip", name):
            workbench_zip = candidate / name
        if re.fullmatch(r"(?:a5-foundation|a5CLI|a5-photo-enhance|a5-devtools-ui)-.*\.tar\.gz", name):
            package_pairs.append((candidate / name, candidate / (name + ".sig")))
    if workbench_zip is None:
        raise BuildError("candidate does not contain a Workbench macOS ZIP")
    if len(package_pairs) != 4:
        raise BuildError("candidate release.json does not list the four signed packages")
    pairs = [(release_path, signature)] + package_pairs
    for data, proof in pairs:
        if not proof.is_file():
            raise BuildError("candidate is missing signature %s" % proof.name)
    verify_signatures(node_bin, public_key, pairs, work_dir)
    return {
        "directory": candidate,
        "release": release,
        "version": version,
        "release_json_sha256": sha256_file(release_path),
        "public_key_sha256": sha256_file(public_key),
        "workbench_zip": workbench_zip,
        "packages": sorted(str(pair[0].name) for pair in package_pairs),
    }


# ---------------------------------------------------------------------------
# runtime discovery and validation


def _find_candidates(root):
    return sorted(path for path in root.glob("*/bin/python3") if path.exists())


def find_python_dist(runtime_dir):
    python_root = Path(runtime_dir) / "python"
    for candidate in _find_candidates(python_root):
        real = candidate.resolve()
        dist = real.parent.parent
        if (dist / "lib").is_dir():
            return dist, real
    fallback = python_root / "bin" / "python3"
    if fallback.exists():
        return fallback.resolve().parent.parent, fallback.resolve()
    raise BuildError("bundled Python not found under %s" % python_root)


def python_version(python_bin, home):
    output = run_clean([python_bin, "-c", "import sys; print(sys.version.split()[0])"], home)
    match = re.search(r"([0-9]+\.[0-9]+\.[0-9]+)", output)
    if not match:
        raise BuildError("cannot parse bundled Python version: %r" % output)
    return match.group(1)


def node_version(node_bin, home):
    output = run_clean([node_bin, "--version"], home).strip()
    match = re.fullmatch(r"v([0-9]+\.[0-9]+\.[0-9]+)", output)
    if not match:
        raise BuildError("cannot parse bundled Node.js version: %r" % output)
    return match.group(1)


def adb_version(adb_bin, home):
    output = run_clean([adb_bin, "version"], home)
    match = re.search(r"Version ([0-9][0-9A-Za-z.\-]*)", output)
    if not match:
        raise BuildError("cannot parse bundled adb version: %r" % output[-400:])
    return match.group(1)


def _check_file(path, label, executable=True):
    path = Path(path)
    if not path.is_file():
        raise BuildError("%s not found: %s" % (label, path))
    if executable and not os.access(path, os.X_OK):
        raise BuildError("%s is not executable: %s" % (label, path))
    return path


def validate_source_runtime(runtime_dir, adb_path):
    runtime_dir = Path(runtime_dir)
    if not runtime_dir.is_dir():
        raise BuildError("runtime directory not found: %s" % runtime_dir)
    node_bin = _check_file(runtime_dir / "node" / "bin" / "node", "bundled Node.js")
    python_dist, python_bin = find_python_dist(runtime_dir)
    python_bin = _check_file(python_bin, "bundled Python")
    site_packages = runtime_dir / "site-packages"
    if not site_packages.is_dir():
        raise BuildError("bundled site-packages not found: %s" % site_packages)
    for entry in ("usb", "edlclient", "serial", "Crypto", "docopt.py", "colorama"):
        if not (site_packages / entry).exists():
            raise BuildError("bundled site-packages is missing %s" % entry)
    libusb = _check_file(runtime_dir / "lib" / "libusb-1.0.dylib", "bundled libusb", executable=False)
    adb_bin = _check_file(adb_path, "bundled adb")
    with tempfile.TemporaryDirectory(prefix="a5-portable-check-") as home:
        home = Path(home)
        node_archs = require_arm64(node_bin, "bundled Node.js")
        python_archs = require_arm64(python_bin, "bundled Python")
        libusb_archs = require_arm64(libusb, "bundled libusb")
        adb_archs = macho_archs(adb_bin)
        if "arm64" not in adb_archs:
            raise BuildError("bundled adb has no arm64 slice (architectures: %s)" % ", ".join(sorted(adb_archs)))
        node = {"path": node_bin, "sha256": sha256_file(node_bin), "bytes": node_bin.stat().st_size,
                "version": node_version(node_bin, home), "archs": node_archs}
        python = {"path": python_bin, "dist": python_dist, "sha256": sha256_file(python_bin),
                  "bytes": python_bin.stat().st_size, "version": python_version(python_bin, home),
                  "archs": python_archs}
        libusb_meta = {"path": libusb, "sha256": sha256_file(libusb), "bytes": libusb.stat().st_size,
                       "archs": libusb_archs}
        adb = {"path": adb_bin, "sha256": sha256_file(adb_bin), "bytes": adb_bin.stat().st_size,
               "version": adb_version(adb_bin, home), "archs": sorted(adb_archs)}
        _import_check(python_bin, site_packages, runtime_dir / "lib", home)
    if int(node["version"].split(".")[0]) < 22:
        raise BuildError("bundled Node.js is %s; Workbench rc.5 requires the verified Node.js 22 runtime" % node["version"])
    major, minor, _patch = (int(part) for part in python["version"].split("."))
    if (major, minor) < (3, 10):
        raise BuildError("bundled Python is %s; Workbench requires Python 3.10 or newer" % python["version"])
    return {
        "node": node,
        "python": python,
        "libusb": libusb_meta,
        "adb": adb,
        "site_packages": site_packages,
    }


IMPORT_PROBE = (
    "import sys, json\n"
    "import usb, usb.core, usb.backend.libusb1, serial, Crypto, docopt, colorama, edlclient\n"
    "backend = usb.backend.libusb1.get_backend()\n"
    "lib = getattr(getattr(backend, 'lib', None), '_name', None)\n"
    "print(json.dumps({'python': sys.version.split()[0], 'prefix': sys.prefix,\n"
    "                  'libusb': lib, 'modules': ['pyusb', 'pyserial', 'pycryptodome',\n"
    "                  'docopt', 'colorama', 'edlclient']}))\n"
)


def _import_check(python_bin, site_packages, lib_dir, home):
    output = run_clean(
        [python_bin, "-B", "-c", IMPORT_PROBE],
        home,
        extra_env={"PYTHONPATH": str(site_packages), "DYLD_LIBRARY_PATH": str(lib_dir), "PYTHONUTF8": "1"},
    )
    try:
        payload = json.loads(output.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise BuildError("bundled Python package probe returned unexpected output: %r" % output[-600:])
    expected = Path(lib_dir, "libusb-1.0.dylib").resolve()
    loaded = Path(payload["libusb"]).resolve() if payload.get("libusb") else None
    if loaded != expected:
        raise BuildError(
            "bundled Python did not load the bundled libusb (expected %s, got %s)" % (expected, loaded)
        )
    return payload


# ---------------------------------------------------------------------------
# copying the Workbench tree and portable runtime


def extract_workbench(workbench_zip, destination):
    destination = Path(destination)
    if destination.exists():
        raise BuildError("staging directory already exists: %s" % destination)
    root = WORKBENCH_ROOT_NAME
    written = 0
    total = 0
    skipped_metadata = 0
    with zipfile.ZipFile(workbench_zip) as archive:
        names = set()
        for info in archive.infolist():
            name = info.filename
            if name in names:
                raise BuildError("Workbench ZIP contains duplicate entry %s" % name)
            names.add(name)
            if info.is_dir():
                continue
            if Path(name).name == ".DS_Store" or name.startswith("__MACOSX/"):
                skipped_metadata += 1
                continue
            pure = Path(name)
            if pure.is_absolute() or ".." in pure.parts or not name.startswith(root + "/"):
                raise BuildError("Workbench ZIP contains an unsafe entry: %s" % name)
            mode = (info.external_attr >> 16) & 0o777
            if stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                raise BuildError("Workbench ZIP contains a symlink entry: %s" % name)
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = archive.read(info)
            target.write_bytes(data)
            target.chmod(mode or 0o644)
            written += 1
            total += len(data)
    for required in (
        "workbench/local-server.mjs",
        "workbench/package_bridge.py",
        "workbench/Start-Offline.command",
        "workbench/Start-Camera.command",
        "workbench/review-public.pem",
        "workbench/release-public.pem",
        "tools/lifecycle.py",
        "foundation/host/lifecycle.py",
        "dist/workbench-acceptance/build.json",
    ):
        if not (destination / root / required).is_file():
            raise BuildError("Workbench ZIP is missing %s" % required)
    return destination / root, {"files": written, "bytes": total, "skipped_metadata_files": skipped_metadata}


def dangling_symlinks(root):
    """Return relative paths of symlinks whose target is missing (source defects)."""

    found = []
    root = Path(root)
    for path in sorted(root.rglob("*")):
        if path.is_symlink() and not path.exists():
            found.append(path.relative_to(root).as_posix())
    return found


def copy_tree_deref(source, target):
    """Copy a tree, dereferencing symlinks and reporting broken ones.

    ``shutil.copytree(..., symlinks=False, ignore_dangling_symlinks=True)``
    mishandles relative symlinks because the dangling check resolves the raw
    link text against the process CWD, so it silently drops ``bin/python3 ->
    python3.12``.  This helper copies symlink targets explicitly and records
    only genuinely missing targets (the old runtime has a few in edlclient).
    """

    source = Path(source)
    target = Path(target)
    skipped = []
    for dirpath, dirnames, filenames in os.walk(source, followlinks=True):
        dirnames[:] = sorted(name for name in dirnames if name not in IGNORE_NAMES)
        relative = Path(dirpath).relative_to(source)
        destination_dir = target / relative
        destination_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(filenames):
            if name in IGNORE_NAMES:
                continue
            item = Path(dirpath) / name
            if not item.exists():
                skipped.append(item.relative_to(source).as_posix())
                continue
            if item.is_dir():  # a followed symlink to a directory
                continue
            shutil.copy2(item, destination_dir / name, follow_symlinks=True)
    return skipped, target


def _copy_runtime_python(source_dist, target_runtime):
    target = target_runtime / "python" / source_dist.name
    if target.exists():
        shutil.rmtree(target)
    skipped, target = copy_tree_deref(source_dist, target)
    for path in target.rglob("*"):
        if path.is_symlink():
            raise BuildError("copied Python runtime still contains a symlink: %s" % path)
    return target, skipped


def _rewrite_console_scripts(site_packages, python_dist_name):
    """Point stale ``site-packages/bin`` shebangs at the bundled interpreter."""

    rewritten = []
    scripts = Path(site_packages) / "bin"
    if not scripts.is_dir():
        return rewritten
    for script in sorted(scripts.iterdir()):
        if not script.is_file():
            continue
        text = script.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines(keepends=True)
        if not lines or not lines[0].startswith("#!"):
            continue
        if len(lines) > 1 and "$(dirname -- \"$(realpath" in lines[1]:
            continue  # already relocatable
        wrapper = (
            "#!/bin/sh\n"
            "'''exec' \"$(dirname -- \"$(realpath -- \"$0\")\")/../../python/%s/bin/python3\" \"$0\" \"$@\"\n"
            "' '''\n" % python_dist_name
        )
        body = lines[3:] if len(lines) > 3 else []
        script.write_text(wrapper + "".join(body), encoding="utf-8")
        script.chmod(0o755)
        rewritten.append(script.name)
    return rewritten


def copy_runtime(runtime_meta, runtime_dir, target_root, platform_tools):
    runtime_root = Path(target_root) / "runtime"
    runtime_dir = Path(runtime_dir)
    node_target = runtime_root / "node" / "bin" / "node"
    write(node_target, (runtime_dir / "node" / "bin" / "node").read_bytes(), 0o755)
    node_license = runtime_dir / "node" / "LICENSE"
    if node_license.is_file():
        write(runtime_root / "node" / "LICENSE", node_license.read_bytes())
    python_dist = runtime_meta["python"]["dist"]
    python_target, python_skipped = _copy_runtime_python(python_dist, runtime_root)
    site_source = runtime_dir / "site-packages"
    site_target = runtime_root / "site-packages"
    if site_target.exists():
        shutil.rmtree(site_target)
    site_skipped, site_target = copy_tree_deref(site_source, site_target)
    skipped = python_skipped + site_skipped
    for path in site_target.rglob("*"):
        if path.is_symlink():
            raise BuildError("copied site-packages still contains a symlink: %s" % path)
    rewritten = _rewrite_console_scripts(site_target, python_target.name)
    lib_target = runtime_root / "lib"
    lib_target.mkdir(parents=True, exist_ok=True)
    libusb_source = runtime_dir / "lib" / "libusb-1.0.dylib"
    write(lib_target / "libusb-1.0.dylib", libusb_source.read_bytes(), 0o755)
    adb_target = Path(target_root) / "platform-tools" / "adb"
    write(adb_target, Path(platform_tools).read_bytes(), 0o755)
    return {
        "python_dist": python_target,
        "node": node_target,
        "python": python_target / "bin" / "python3",
        "libusb": lib_target / "libusb-1.0.dylib",
        "adb": adb_target,
        "site_packages": site_target,
        "rewritten_console_scripts": rewritten,
        "skipped_dangling_symlinks": skipped,
    }


def validate_target_runtime(target, expected, home):
    """Validate the copied tree with the sanitized environment used by launchers."""

    node = target["node"]
    python = target["python"]
    adb = target["adb"]
    require_arm64(node, "portable Node.js")
    require_arm64(python.resolve(), "portable Python")
    require_arm64(target["libusb"], "portable libusb")
    archs = macho_archs(adb)
    if "arm64" not in archs:
        raise BuildError("portable adb has no arm64 slice")
    observed = {
        "node_version": node_version(node, home),
        "python_version": python_version(python, home),
        "adb_version": adb_version(adb, home),
    }
    if observed["node_version"] != expected["node"]["version"]:
        raise BuildError("portable Node.js version changed while copying")
    if observed["python_version"] != expected["python"]["version"]:
        raise BuildError("portable Python version changed while copying")
    if observed["adb_version"] != expected["adb"]["version"]:
        raise BuildError("portable adb version changed while copying")
    probe = _import_check(python, target["site_packages"], target["libusb"].parent, home)
    prefix = Path(probe["prefix"]).resolve()
    expected_prefix = target["python_dist"].resolve()
    if prefix != expected_prefix:
        raise BuildError("portable Python resolved outside its bundled tree: %s" % prefix)
    observed["python_prefix"] = str(prefix)
    observed["pyusb_libusb"] = probe["libusb"]
    observed["imported"] = probe["modules"]
    observed["adb_archs"] = sorted(archs)
    return observed


# ---------------------------------------------------------------------------
# generated launchers and documentation

PORTABLE_ENV = """#!/bin/sh
# Generated by tools/build-portable.py: portable runtime environment.
# Source this file after setting A5_PORTABLE_ROOT to the Workbench folder.
A5_ROOT=${A5_PORTABLE_ROOT:?portable launcher must set A5_PORTABLE_ROOT}
A5_RUNTIME="$A5_ROOT/runtime"
A5_NODE="$A5_RUNTIME/node/bin/node"
A5_ADB_DIR="$A5_ROOT/platform-tools"

A5_PYTHON=
for candidate in "$A5_RUNTIME"/python/*/bin/python3 "$A5_RUNTIME/python/bin/python3"; do
  if [ -x "$candidate" ]; then
    A5_PYTHON=$candidate
    break
  fi
done
if [ -z "$A5_PYTHON" ]; then
  printf '内置 Python 运行时缺失，请重新解压完整的便携版。\\n' >&2
  exit 1
fi
if [ ! -x "$A5_NODE" ]; then
  printf '内置 Node 运行时缺失，请重新解压完整的便携版。\\n' >&2
  exit 1
fi
if [ ! -x "$A5_ADB_DIR/adb" ]; then
  printf '内置 adb 缺失，请重新解压完整的便携版。\\n' >&2
  exit 1
fi

A5_ADB="$A5_ADB_DIR/adb"
export A5_ROOT A5_RUNTIME A5_NODE A5_PYTHON A5_ADB A5_ADB_DIR
export PATH="$A5_RUNTIME/node/bin:$A5_ADB_DIR:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONPATH="$A5_RUNTIME/site-packages"
export DYLD_LIBRARY_PATH="$A5_RUNTIME/lib"
export PYTHONUTF8=1
# Never let a host Python installation leak into the bundled interpreter.
unset PYTHONHOME
"""

START_OFFLINE = """#!/bin/sh
# Action 5 Workbench portable offline preview.
# Uses only the bundled Node.js, Python and adb; no host dependencies.
set -eu
cd "$(dirname "$0")/.."
A5_PORTABLE_ROOT=$PWD
export A5_PORTABLE_ROOT
. ./workbench/portable-env.sh

folder=$(mktemp -d "${TMPDIR:-/tmp}/a5-workbench-portable.XXXXXXXX")
"$A5_PYTHON" -B tools/lifecycle.py --fixture "$folder/camera" init >/dev/null
"$A5_NODE" workbench/local-server.mjs --fixture "$folder/camera" --imports "$folder/imports" \\
  --trust-key workbench/review-public.pem >"$folder/server.out" 2>"$folder/server.err" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT INT TERM
round=0
while [ ! -s "$folder/server.out" ] && kill -0 "$pid" 2>/dev/null && [ "$round" -lt 100 ]; do
  sleep .1
  round=$((round+1))
done
url=$(head -1 "$folder/server.out" 2>/dev/null || true)
case "$url" in
  http://127.0.0.1:*/) ;;
  *)
    printf '工作台未能启动。\\n' >&2
    if [ -f "$folder/server.err" ]; then cat "$folder/server.err" >&2; fi
    exit 1
    ;;
esac
printf '%s\\n' "$url"
if [ "${A5_NO_OPEN:-0}" != "1" ]; then
  /usr/bin/open "$url"
fi
printf '关闭此终端窗口即可停止工作台（临时目录：%s）。\\n' "$folder"
wait "$pid"
"""

START_CAMERA = """#!/bin/sh
# Action 5 Workbench portable camera connection.
# Uses only the bundled Node.js, Python and adb; the camera itself must be
# connected by the user and already allow Root ADB.
set -eu
cd "$(dirname "$0")/.."
A5_PORTABLE_ROOT=$PWD
export A5_PORTABLE_ROOT
. ./workbench/portable-env.sh
printf '请输入相机的八位机身标识（USB 产品名中的后八位）\\n'
read -r camera_id
exec "$A5_NODE" workbench/local-server.mjs --camera "$camera_id" --release-key workbench/release-public.pem
"""

START_MENU = """#!/bin/sh
# Action 5 Workbench portable mode chooser (used by the DMG .app shell).
set -eu
cd "$(dirname "$0")"
printf 'Action 5 工作台（便携版）\\n'
printf '  1) 离线预览（模拟设备，安全）\\n'
printf '  2) 连接相机（需要已 Root ADB 的受支持 Action 5 Pro）\\n'
printf '请选择 [1/2]，直接回车默认 1：'
choice=
read -r choice || true
case "${choice:-1}" in
  2) exec ./Start-Camera.command ;;
  *) exec ./Start-Offline.command ;;
esac
"""

APP_LAUNCHER = """#!/bin/sh
# Generated by tools/build-portable.py: open the portable mode chooser.
set -eu
app_dir=$(CDPATH= cd -- "$(dirname -- "$0")/../Resources/Action5-Workbench" && pwd)
exec /usr/bin/open -a Terminal "$app_dir/workbench/Start-Menu.command"
"""

PORTABLE_QUICKSTART = """# 便携版工作台使用说明

本目录自带 Node.js、Python、adb、libusb、pyusb 和 edlclient，目标 Mac 不需要预装
Node.js、Python 或 ADB。当前构建只覆盖 arm64（Apple Silicon）macOS。

## 启动

- 离线预览（安全，只写临时模拟目录）：双击 `workbench/Start-Offline.command`。
  自动化冒烟时可设置 `A5_NO_OPEN=1` 跳过自动打开浏览器。
- 连接相机：双击 `workbench/Start-Camera.command`，输入相机 USB 产品名中的八位机身
  标识；相机需要已具备 Root ADB，并停在普通取景、退出 USB 弹窗。
- DMG 中的 `Action5 Workbench.app` 会打开同样的模式选择菜单。

启动器只使用本目录 `runtime/` 和 `platform-tools/` 内的运行时，并通过
`workbench/portable-env.sh` 设置 `PATH`、`PYTHONPATH` 和 `DYLD_LIBRARY_PATH`。

## 边界

- 本便携版外层重新打包，不改动 `dist/workbench-acceptance` 中已签名的四个能力包，
  也不改动原始候选的 `release.json`。原始候选完整副本位于外层 `candidate/`。
- 离线预览使用的默认选择为 Foundation + a5CLI。
- 未做真机相机验收；相机模式仍需用户按候选 QUICKSTART 的前置条件操作。
- 未做代码签名/公证；通过网络传输后如被 Gatekeeper 拦截，需在“系统设置 > 隐私与
  安全性”中允许，或从本地构建目录直接运行。
- 运行时来源与许可见 `THIRD_PARTY_PORTABLE.md` 和 `PORTABLE-LICENSES/`。
"""


def write_launchers(workbench_root):
    workbench = Path(workbench_root) / "workbench"
    write(workbench / "portable-env.sh", PORTABLE_ENV, 0o644)
    write(workbench / "Start-Offline.command", START_OFFLINE, 0o755)
    write(workbench / "Start-Camera.command", START_CAMERA, 0o755)
    write(workbench / "Start-Menu.command", START_MENU, 0o755)
    write(workbench / "QUICKSTART.md", PORTABLE_QUICKSTART, 0o644)
    return [
        "workbench/portable-env.sh",
        "workbench/Start-Offline.command",
        "workbench/Start-Camera.command",
        "workbench/Start-Menu.command",
        "workbench/QUICKSTART.md",
    ]


def copy_license_texts(license_dir, tree):
    """Copy available third-party license texts into PORTABLE-LICENSES/."""

    license_dir = Path(license_dir) if license_dir else None
    target = Path(tree) / "PORTABLE-LICENSES"
    target.mkdir(parents=True, exist_ok=True)
    entries = {}
    for spec in LICENSES:
        entry = dict(spec)
        text_name = spec.get("text")
        copied = False
        if text_name and license_dir and (license_dir / text_name).is_file():
            write(target / text_name, (license_dir / text_name).read_bytes())
            entry["text_path"] = "PORTABLE-LICENSES/" + text_name
            entry["text_source"] = str(license_dir / text_name)
            copied = True
        elif spec["in_tree"] and (Path(tree) / spec["in_tree"]).is_file():
            entry["text_path"] = spec["in_tree"]
            entry["text_source"] = "runtime-shipped"
            copied = True
        else:
            entry["text_path"] = None
            entry["text_source"] = None
        entry["text_bundled"] = copied
        entries[spec["key"]] = entry
    return entries


def write_third_party(tree, candidate, runtime_meta, licenses, runtime_source, adb_source):
    lines = [
        "# 便携版第三方组件、来源与许可证",
        "",
        "本文件由 `tools/build-portable.py` 生成。便携版把下列组件随工作台一起分发；",
        "已签名能力包与原始候选 `release.json` 未作任何改动（副本位于外层 `candidate/`）。",
        "",
        "- 候选版本：`%s`" % candidate["version"],
        "- 候选 `release.json` SHA-256：`%s`" % candidate["release_json_sha256"],
        "- 运行时来源目录：`%s`" % runtime_source,
        "- adb 来源：`%s`" % adb_source,
        "",
        "| 组件 | 版本 | 架构 | 许可证 | 随包许可证文本 | 上游/来源 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for key, entry in licenses.items():
        version = ""
        archs = ""
        if key == "node":
            version = "v" + runtime_meta["node"]["version"]
            archs = ", ".join(runtime_meta["node"]["archs"])
        elif key == "python":
            version = runtime_meta["python"]["version"]
            archs = ", ".join(runtime_meta["python"]["archs"])
        elif key == "libusb":
            version = "1.0.x（随旧 runtime 提供）"
            archs = ", ".join(runtime_meta["libusb"]["archs"])
        elif key == "adb":
            version = runtime_meta["adb"]["version"]
            archs = ", ".join(runtime_meta["adb"]["archs"])
        elif key == "edlclient":
            version = "随旧 runtime 提供（bkerler/edl）"
            archs = "纯 Python"
        elif key in ("pyusb", "pyserial", "colorama", "docopt", "pycryptodome"):
            version = "见 site-packages dist-info"
            archs = "纯 Python"
        if entry.get("metadata_only") and entry.get("text_path"):
            text = "见 `%s`（BSD 声明）" % entry["text_path"]
        else:
            text = "`%s`" % entry["text_path"] if entry.get("text_path") else "未随构建输入提供全文；见上游链接"
        lines.append(
            "| %s | %s | %s | %s | %s | %s |"
            % (
                entry["name"],
                version or "-",
                archs or "-",
                entry["id"],
                text,
                entry["upstream"],
            )
        )
    lines += [
        "",
        "## Python 运行时说明",
        "",
        "Python 来自旧零安装运行时（python-build-standalone / CPython %s）。该分发包还会"
        % runtime_meta["python"]["version"],
        "静态或动态携带 OpenSSL、Expat、bzip2、liblzma、zlib、SQLite、Tcl/Tk 等第三方组件，",
        "其完整许可清单由上游发行包负责；旧 runtime 目录只带 `BUILD` 标记，没有单独的",
        "NOTICE 汇总，本次仅能记录解释器本身的 PSF-2.0 文本与上游链接。",
        "",
        "libusb 许可文本来自构建机 Homebrew `libusb 1.0.30` 的 COPYING；随包 dylib 自身",
        "没有内嵌版本号，因此版本记为 1.0.x。",
        "",
        "## 已签名能力包",
        "",
    ]
    for name in candidate["packages"]:
        lines.append("- `dist/workbench-acceptance/%s`（SHA-256 见候选 `release.json`）" % name)
    lines += [
        "",
        "## 未纳入的组件",
        "",
        "- Playwright/Chrome：仅用于开发验收，不进入便携候选。",
        "- 工程镜像、固件、QNN/QAIRT、DJI/QTI/Embedded Wizard 私有运行组件：不随本便携版分发。",
        "- 用户 CUBE、A5LT 与媒体：不随本便携版分发。",
        "- `site-packages/bin` 中的 pyserial 控制台脚本 shebang 已在本构建中改写为指向内置",
        "  Python；工作台本身只使用模块导入，不依赖这些脚本。",
        "",
        "项目自有代码使用 GPL-3.0-or-later，自有文档与图使用 CC BY-SA 4.0；",
        "候选根目录的 `LICENSE`、`NOTICE.md`、`LICENSES/` 与 `THIRD_PARTY.md` 保持原样。",
        "",
    ]
    return "\n".join(lines)


def write_portable_readme(tree, candidate, runtime_meta, build_command):
    lines = [
        "# Action 5 Workbench 便携版（零依赖）",
        "",
        "本工作台目录自带 Node.js、Python、adb、libusb、pyusb 和 edlclient。",
        "目标 Mac 不需要预装 Node.js、Python 或 ADB；仅支持 arm64（Apple Silicon）macOS。",
        "",
        "- 离线预览：双击 `workbench/Start-Offline.command`（模拟设备，只写临时目录）。",
        "  自动化冒烟时可设置 `A5_NO_OPEN=1` 跳过自动打开浏览器。",
        "- 连接相机：双击 `workbench/Start-Camera.command`，输入八位机身标识。",
        "- DMG 中的 App 会打开模式选择菜单；完整的 `workbench/QUICKSTART.md` 是使用说明。",
        "",
        "## 运行时版本（本次构建实测）",
        "",
        "- Node.js：`%s`（arm64）" % ("v" + runtime_meta["node"]["version"]),
        "- Python：`%s`（arm64，site-packages 含 pyusb/edlclient/pyserial/pycryptodome 等）"
        % runtime_meta["python"]["version"],
        "- adb：`%s`（arm64 切片存在）" % runtime_meta["adb"]["version"],
        "- libusb：arm64 dylib，位于 `runtime/lib/libusb-1.0.dylib`",
        "",
        "## 校验",
        "",
        "外层 `portable-inventory.json` 列出便携目录内每个文件的 SHA-256、来源与许可证指针。",
        "构建脚本内置 `--self-check`，并在 `--smoke` 时用仅含系统目录的 PATH 启动离线模式，",
        "验证 `/api/state`、默认 Foundation+a5CLI 和相机启动器的 UI 响应。",
        "",
        "## 构建命令",
        "",
        "```sh",
        build_command,
        "```",
        "",
        "构建需要：一个已验候选目录（如 `dist/m6/Action5-1.0.0-rc.5`）、旧 runtime 目录",
        "（含 `node/bin/node`、`python/*/bin/python3`、`site-packages`、`lib/libusb-1.0.dylib`）",
        "以及同级的 `platform-tools/adb`；构建过程只读这些输入，不联网。",
        "",
        "## 已知边界",
        "",
        "- 未做真机相机验收；相机模式仍取决于相机的 Root ADB 前置状态。",
        "- 未做 Apple 代码签名/公证；通过浏览器下载后可能被 Gatekeeper 隔离。",
        "- CPython 的 `_sysconfigdata__darwin_darwin.py` 保留上游构建路径（仅供 pip/编译类",
        "  操作使用），工作台运行与模块导入不受影响。",
        "- 外层便携 ZIP/DMG 是重新打包的派生工件；原始候选工件保持逐字节不变。",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# sanitized-PATH smoke tests


def _read_server_url(process, timeout):
    selector = select.poll()
    selector.register(process.stdout, select.POLLIN | select.POLLHUP)
    collected = b""
    deadline = time.time() + timeout
    pattern = re.compile(rb"http://127\.0\.0\.1:[0-9]+/")
    while time.time() < deadline:
        events = selector.poll(100)
        if not events:
            if process.poll() is not None:
                rest = process.stdout.read() or b""
                collected += rest
                break
            continue
        chunk = os.read(process.stdout.fileno(), 8192)
        if not chunk:
            break
        collected += chunk
        match = pattern.search(collected)
        if match:
            return match.group(0).decode()
    match = pattern.search(collected)
    if match:
        return match.group(0).decode()
    raise BuildError(
        "portable launcher did not report a local URL; output=%r stderr=%r"
        % (collected[-600:], (process.stderr.read() or b"")[-600:] if process.stderr else b"")
    )


def _http(url, token=None, payload=None, timeout=20):
    headers = {"Connection": "close"}
    data = None
    method = "GET"
    if token:
        headers["x-a5-session"] = token
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["content-type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def _terminate(process):
    try:
        os.killpg(process.pid, 15)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, 9)
        except ProcessLookupError:
            pass
        process.wait(timeout=10)
    for stream in (process.stdin, process.stdout, process.stderr):
        try:
            if stream is not None:
                stream.close()
        except OSError:
            pass


def _launch(script, home, extra_env=None, stdin=None):
    env = clean_env(home, extra_env)
    return subprocess.Popen(
        [str(script)],
        cwd=str(Path(script).resolve().parents[1]),
        stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    )


def smoke_offline(workbench_root, work_dir):
    """Start Start-Offline.command with a sanitized PATH and verify the API."""

    workbench_root = Path(workbench_root)
    home = Path(work_dir) / "smoke-home"
    home.mkdir(parents=True, exist_ok=True)
    process = _launch(
        workbench_root / "workbench" / "Start-Offline.command",
        home,
        {"A5_NO_OPEN": "1"},
    )
    try:
        url = _read_server_url(process, 90)
        html = _http(url)
        token_match = re.search(r'name="a5-session" content="([a-f0-9]{32,})"', html)
        if not token_match:
            raise BuildError("offline UI did not embed a Workbench session token")
        token = token_match.group(1)
        state = json.loads(_http(url + "api/state", token=token))
        if state.get("mode") != "fixture" or state.get("protocol") != 2:
            raise BuildError("offline state is not the expected fixture protocol 2: %r" % state)
        if set(state.get("available", {})) != {"foundation", "a5CLI"}:
            raise BuildError("offline preview does not offer Foundation+a5CLI: %r" % state.get("available"))
        if state.get("installed"):
            raise BuildError("fresh fixture unexpectedly reports installed packages")
        app_js = _http(url + "app.js")
        default_selection = bool(re.search(r'new Set\(\["foundation", "a5CLI"\]\)', app_js))
        if not default_selection:
            raise BuildError("web UI no longer defaults to Foundation+a5CLI")
        plan = json.loads(
            _http(
                url + "api/plan",
                token=token,
                payload={"action": "install", "packages": ["foundation", "a5CLI"]},
            )
        )
        if plan.get("packages") != ["foundation", "a5CLI"]:
            raise BuildError("default install plan does not select Foundation+a5CLI: %r" % plan)
        after = plan.get("after", {})
        if after.get("foundation") != "0.4.2" or after.get("a5CLI") != "0.4.0":
            raise BuildError("default install plan has unexpected versions: %r" % after)
        return {
            "ok": True,
            "url": url,
            "ui_html_bytes": len(html.encode()),
            "protocol": state.get("protocol"),
            "mode": state.get("mode"),
            "available": sorted(state.get("available", {})),
            "default_selection": ["foundation", "a5CLI"],
            "plan_after": after,
            "sanitized_path": CLEAN_PATH,
        }
    finally:
        _terminate(process)


def smoke_camera(workbench_root, work_dir):
    """Start Start-Camera.command with a dummy id; only the UI is fetched.

    The camera-mode server does not touch ADB, USB or the camera until an API
    call is made, so this proves the portable environment without accessing
    any device.
    """

    workbench_root = Path(workbench_root)
    home = Path(work_dir) / "camera-smoke-home"
    home.mkdir(parents=True, exist_ok=True)
    process = _launch(
        workbench_root / "workbench" / "Start-Camera.command",
        home,
        stdin="00000000\n",
    )
    try:
        assert process.stdin is not None
        process.stdin.write(b"00000000\n")
        process.stdin.flush()
        process.stdin.close()
        url = _read_server_url(process, 90)
        html = _http(url)
        if "Action 5 工作台" not in html or "WORKBENCH_SESSION" in html:
            raise BuildError("camera-mode launcher did not serve the Workbench UI")
        return {
            "ok": True,
            "url": url,
            "ui_html_bytes": len(html.encode()),
            "camera_api_not_exercised": True,
            "sanitized_path": CLEAN_PATH,
        }
    finally:
        _terminate(process)


# ---------------------------------------------------------------------------
# packaging


def zip_tree(tree, destination):
    tree = Path(tree)
    destination = Path(destination)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(tree.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(tree.parent).as_posix()
            info = zipfile.ZipInfo(relative, ZIP_DATE)
            info.create_system = 3
            mode = 0o100755 if os.access(path, os.X_OK) else 0o100644
            info.external_attr = mode << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return destination


def _hdiutil(args):
    result = subprocess.run(["/usr/bin/hdiutil"] + [str(arg) for arg in args], capture_output=True)
    if result.returncode:
        raise BuildError(
            "hdiutil failed: %s\n%s" % (" ".join(str(a) for a in args), result.stderr.decode("utf-8", "replace")[-2000:])
        )
    return result.stdout.decode("utf-8", "replace")


def make_app_dmg(tree, destination, version, work_dir):
    if sys.platform != "darwin":
        raise BuildError("DMG creation requires macOS (hdiutil)")
    staging = Path(work_dir) / "dmg-staging"
    if staging.exists():
        shutil.rmtree(staging)
    app = staging / "Action5 Workbench.app"
    resources = app / "Contents" / "Resources"
    resources.mkdir(parents=True)
    shutil.copytree(Path(tree), resources / WORKBENCH_ROOT_NAME, symlinks=False)
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    launch = macos / "launch"
    write(launch, APP_LAUNCHER, 0o755)
    write(
        app / "Contents" / "Info.plist",
        plistlib.dumps(
            {
                "CFBundleName": "Action5 Workbench Portable",
                "CFBundleDisplayName": "Action5 Workbench",
                "CFBundleIdentifier": "local.action5.workbench.portable",
                "CFBundleExecutable": "launch",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": version,
                "CFBundleVersion": "1",
                "CFBundleInfoDictionaryVersion": "6.0",
                "NSHighResolutionCapable": True,
            }
        ),
    )
    write(staging / "PORTABLE-README.md", (Path(tree) / "README-PORTABLE.md").read_bytes())
    (staging / "Applications").symlink_to("/Applications")
    _hdiutil(
        [
            "create",
            "-quiet",
            "-format",
            "UDZO",
            "-volname",
            "Action5 Workbench Portable " + version,
            "-srcfolder",
            staging,
            destination,
        ]
    )
    shutil.rmtree(staging)
    return Path(destination)


# ---------------------------------------------------------------------------
# inventory


def _license_key(relative):
    if relative.startswith("runtime/node/"):
        return "node"
    if relative.startswith("runtime/python/"):
        return "python"
    if relative.startswith("runtime/lib/"):
        return "libusb"
    if relative.startswith("platform-tools/"):
        return "adb"
    if relative.startswith("PORTABLE-LICENSES/"):
        name = relative.rsplit("/", 1)[-1].lower()
        for marker, key in (("node-", "node"), ("python-", "python"), ("libusb-", "libusb"),
                            ("android-", "adb"), ("edl-", "edlclient"), ("pyusb-", "pyusb")):
            if name.startswith(marker):
                return key
        return "license-text"
    if relative.startswith("runtime/site-packages/"):
        tail = relative[len("runtime/site-packages/"):]
        top = tail.split("/", 1)[0]
        mapping = {
            "usb": "pyusb",
            "edlclient": "edlclient",
            "serial": "pyserial",
            "Crypto": "pycryptodome",
            "colorama": "colorama",
            "docopt.py": "docopt",
            "pyserial-3.5.dist-info": "pyserial",
            "pyusb-1.3.1.dist-info": "pyusb",
            "colorama-0.4.6.dist-info": "colorama",
            "docopt-0.6.2.dist-info": "docopt",
            "pycryptodome-4.5.0.dist-info": "pycryptodome",
            "bin": "pyserial",
        }
        return mapping.get(top, "python-site-packages")
    return "candidate"


def _source_for(relative, candidate_zip_name, runtime_source, adb_source, generated=()):
    if relative.startswith("runtime/node/"):
        return "runtime-dir:node/" + relative[len("runtime/node/"):]
    if relative.startswith("runtime/python/"):
        tail = relative[len("runtime/python/"):]
        return "runtime-dir:python/" + tail
    if relative.startswith("runtime/site-packages/"):
        tail = relative[len("runtime/site-packages/"):]
        if tail.startswith("bin/") and "pyserial-" in tail:
            return "runtime-dir:site-packages/" + tail + " (shebang rewritten)"
        return "runtime-dir:site-packages/" + tail
    if relative.startswith("runtime/lib/"):
        return "runtime-dir:lib/" + relative[len("runtime/lib/"):]
    if relative.startswith("platform-tools/"):
        return "platform-tools:" + relative[len("platform-tools/"):]
    if relative.startswith("PORTABLE-LICENSES/"):
        return "license-dir:" + relative[len("PORTABLE-LICENSES/"):]
    if relative in generated or relative in ("README-PORTABLE.md", "THIRD_PARTY_PORTABLE.md"):
        return "generated:tools/build-portable.py"
    return "candidate:%s!Action5-Workbench/%s" % (candidate_zip_name, relative)


def build_inventory(tree, candidate, runtime_meta, licenses, runtime_source, adb_source, workbench_zip_name, generated=()):
    tree = Path(tree)
    files = {}
    total_bytes = 0
    for path in sorted(tree.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(tree).as_posix()
        size = path.stat().st_size
        total_bytes += size
        files[relative] = {
            "sha256": sha256_file(path),
            "bytes": size,
            "source": _source_for(relative, workbench_zip_name, runtime_source, adb_source, generated),
            "license": _license_key(relative),
        }
    runtime_components = {
        "node": {
            "version": "v" + runtime_meta["node"]["version"],
            "sha256": runtime_meta["node"]["sha256"],
            "bytes": runtime_meta["node"]["bytes"],
            "archs": runtime_meta["node"]["archs"],
            "license": "node",
        },
        "python": {
            "version": runtime_meta["python"]["version"],
            "dist": runtime_meta["python"]["dist"].name,
            "sha256": runtime_meta["python"]["sha256"],
            "bytes": runtime_meta["python"]["bytes"],
            "archs": runtime_meta["python"]["archs"],
            "license": "python",
        },
        "libusb": {
            "sha256": runtime_meta["libusb"]["sha256"],
            "bytes": runtime_meta["libusb"]["bytes"],
            "archs": runtime_meta["libusb"]["archs"],
            "license": "libusb",
        },
        "adb": {
            "version": runtime_meta["adb"]["version"],
            "sha256": runtime_meta["adb"]["sha256"],
            "bytes": runtime_meta["adb"]["bytes"],
            "archs": runtime_meta["adb"]["archs"],
            "license": "adb",
        },
        "site_packages": {"python_packages": ["pyusb", "pyserial", "pycryptodome", "docopt", "colorama", "edlclient"]},
    }
    return {
        "schema": SCHEMA,
        "candidate": {
            "version": candidate["version"],
            "release_json_sha256": candidate["release_json_sha256"],
            "release_json_signature_verified": True,
            "public_key_sha256": candidate["public_key_sha256"],
            "workbench_zip": workbench_zip_name,
            "packages": candidate["packages"],
        },
        "runtime": {
            "source": str(runtime_source),
            "platform_tools": str(adb_source),
            "components": runtime_components,
        },
        "licenses": licenses,
        "files": files,
        "totals": {"files": len(files), "bytes": total_bytes},
    }


def portable_path_references(tree, runtime_source):
    """Record text files that still mention the old runtime build path."""

    runtime_source = Path(runtime_source).resolve()
    needles = {str(runtime_source)}
    # The old bundle copied a prepared runtime from <bundle>/runtime into
    # <bundle>/app/Action 5 工作台/runtime; CPython build metadata can still
    # mention the former install prefix, so include any sibling runtime that
    # looks like the prepared source directory.
    for ancestor in runtime_source.parents:
        candidate = ancestor / "runtime"
        if candidate.is_dir() and candidate.resolve() != runtime_source:
            needles.add(str(candidate.resolve()))
    suffix_map = {
        ".py", ".txt", ".json", ".sh", ".command", ".mjs", ".js", ".md",
        ".pem", ".plist", ".cfg", ".pc", ".rst", ".toml", ".csv", ".inc",
    }
    found = []
    for base in (Path(tree) / "runtime", Path(tree) / "platform-tools"):
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            script = path.parent.name == "bin" and path.parent.parent.name == "site-packages"
            if not script and path.suffix not in suffix_map:
                continue
            if path.stat().st_size > 4 << 20:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if any(needle in text for needle in needles):
                found.append(path.relative_to(tree).as_posix())
    return sorted(found)


# ---------------------------------------------------------------------------
# main build flow


def default_output(candidate_dir, version):
    return ROOT / "dist" / "portable" / version


def build(args):
    candidate_path = Path(args.candidate).resolve()
    runtime_dir = Path(args.runtime_dir).resolve()
    adb_path = Path(args.adb).resolve() if args.adb else runtime_dir.parent / "platform-tools" / "adb"
    license_dir = Path(args.license_dir).resolve() if args.license_dir else DEFAULT_LICENSE_DIR
    if not adb_path.is_file():
        raise BuildError(
            "bundled adb not found at %s; pass --adb or use a runtime directory next to platform-tools/" % adb_path
        )
    if args.self_check:
        with tempfile.TemporaryDirectory(prefix="a5-portable-check-") as check:
            candidate = verified_candidate(candidate_path, _early_node(runtime_dir), Path(check))
            runtime_meta = validate_source_runtime(runtime_dir, adb_path)
        return {
            "candidate": {
                "directory": str(candidate_path),
                "version": candidate["version"],
                "release_json_sha256": candidate["release_json_sha256"],
                "workbench_zip": candidate["workbench_zip"].name,
                "packages": candidate["packages"],
            },
            "runtime": {
                "source": str(runtime_dir),
                "node": "v" + runtime_meta["node"]["version"],
                "python": runtime_meta["python"]["version"],
                "adb": runtime_meta["adb"]["version"],
                "libusb_archs": runtime_meta["libusb"]["archs"],
                "adb_archs": runtime_meta["adb"]["archs"],
                "python_dist": runtime_meta["python"]["dist"].name,
            },
            "licenses": {
                spec["key"]: bool(license_dir / spec["text"]) if spec.get("text") else None
                for spec in LICENSES
            },
        }
    work_parent = ROOT / "dist" / "portable"
    work_parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=".portable-build-", dir=work_parent))
    try:
        result = _build_into(args, candidate_path, runtime_dir, adb_path, license_dir, work_dir)
        output = Path(args.output).resolve() if args.output else default_output(candidate_path, result["version"])
        if output.exists():
            raise BuildError("output directory already exists: %s (choose a new path)" % output)
        output.mkdir(parents=True)
        try:
            for name in result["artifacts"]:
                shutil.move(str(work_dir / name), str(output / name))
            for name in result["directories"]:
                shutil.move(str(work_dir / name), str(output / name))
        except Exception:
            shutil.rmtree(output, ignore_errors=True)
            raise
        sums = []
        for path in sorted(output.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(output).as_posix()
            if relative == "SHA256SUMS":
                continue
            sums.append("%s  %s\n" % (sha256_file(path), relative))
        write(output / "SHA256SUMS", "".join(sums))
        result["output"] = output
        return result
    finally:
        remove_tree(work_dir)


def _early_node(runtime_dir):
    node = Path(runtime_dir) / "node" / "bin" / "node"
    if not node.is_file():
        raise BuildError("bundled Node.js not found: %s" % node)
    return node


def _build_into(args, candidate_path, runtime_dir, adb_path, license_dir, work_dir):
    work_dir = Path(work_dir)
    check_home = work_dir / "check-home"
    check_home.mkdir()
    runtime_meta = validate_source_runtime(runtime_dir, adb_path)
    candidate = verified_candidate(candidate_path, runtime_meta["node"]["path"], work_dir)
    version = candidate["version"]
    tree_parent = work_dir / "tree"
    tree_parent.mkdir()
    workbench_root, zip_stats = extract_workbench(candidate["workbench_zip"], tree_parent / "workbench-tree")
    if workbench_root.name != WORKBENCH_ROOT_NAME:
        raise BuildError("unexpected Workbench root folder: %s" % workbench_root.name)

    copied = copy_runtime(runtime_meta, runtime_dir, workbench_root, adb_path)
    target_meta = validate_target_runtime(copied, runtime_meta, check_home)
    for key in ("python_prefix", "pyusb_libusb"):
        try:
            target_meta[key] = Path(target_meta[key]).relative_to(workbench_root).as_posix()
        except ValueError:
            pass
    licenses = copy_license_texts(license_dir, workbench_root)
    licenses["candidate"] = {
        "key": "candidate",
        "name": "Action 5 Enhance candidate (signed packages + Workbench tree)",
        "id": "GPL-3.0-or-later / CC-BY-SA-4.0 (candidate LICENSE/NOTICE)",
        "upstream": "candidate/",
        "text_path": "LICENSE",
        "text_bundled": True,
    }
    licenses["python-site-packages"] = {
        "key": "python-site-packages",
        "name": "Other bundled Python site-packages",
        "id": "mixed (see dist-info)",
        "upstream": "runtime/site-packages",
        "text_path": "runtime/site-packages",
        "text_bundled": True,
    }
    launchers = write_launchers(workbench_root)

    build_command = (
        "python3 tools/build-portable.py --candidate dist/m6/Action5-%s "
        "--runtime-dir \"$A5_RUNTIME\" --output dist/portable/%s --smoke"
        % (version, version)
    )
    write(workbench_root / "THIRD_PARTY_PORTABLE.md",
          write_third_party(tree=workbench_root, candidate=candidate, runtime_meta=runtime_meta,
                            licenses=licenses, runtime_source=runtime_dir, adb_source=adb_path))
    write(workbench_root / "README-PORTABLE.md",
          write_portable_readme(tree=workbench_root, candidate=candidate, runtime_meta=runtime_meta,
                                build_command=build_command))

    smoke = {"offline": None, "camera": None}
    if args.smoke:
        smoke["offline"] = smoke_offline(workbench_root, work_dir)
        smoke["camera"] = smoke_camera(workbench_root, work_dir)

    inventory = build_inventory(workbench_root, candidate, runtime_meta, licenses, runtime_dir,
                                adb_path, candidate["workbench_zip"].name,
                                generated=tuple(launchers) + ("README-PORTABLE.md", "THIRD_PARTY_PORTABLE.md"))
    references = portable_path_references(workbench_root, runtime_dir)
    inventory["portable_path_references"] = {
        "source": str(runtime_dir),
        "files": references,
    }
    inventory["limitations"] = {
        "skipped_dangling_symlinks": copied.get("skipped_dangling_symlinks", []),
        "note": "旧 runtime 中的悬空符号链接不会复制；edlclient 的 edl.py 入口在源 runtime 中即为悬空。",
    }
    inventory["validation"] = {
        "sanitized_path": CLEAN_PATH,
        "node_version": "v" + target_meta["node_version"],
        "python_version": target_meta["python_version"],
        "adb_version": target_meta["adb_version"],
        "python_prefix": target_meta["python_prefix"],
        "pyusb_libusb": target_meta["pyusb_libusb"],
        "imported_python_modules": target_meta["imported"],
    }
    write(work_dir / "portable-inventory.json", encode(inventory))

    zip_name = "Action5-Workbench-%s-macOS-Portable.zip" % version
    zip_tree(workbench_root, work_dir / zip_name)
    dmg_name = None
    if not args.skip_dmg:
        dmg_name = "Action5-Workbench-%s-macOS-Portable.dmg" % version
        make_app_dmg(workbench_root, work_dir / dmg_name, version, work_dir)

    output_root_docs = ("THIRD_PARTY_PORTABLE.md", "README-PORTABLE.md")
    for name in output_root_docs:
        write(work_dir / name, (workbench_root / name).read_bytes())

    if args.smoke:
        write(work_dir / "portable-smoke.json", encode({
            "schema": SCHEMA,
            "candidate_version": version,
            "sanitized_path": CLEAN_PATH,
            "offline": smoke["offline"],
            "camera": smoke["camera"],
        }))

    artifacts = ["portable-inventory.json", zip_name]
    if dmg_name:
        artifacts.append(dmg_name)
    if args.smoke:
        artifacts.append("portable-smoke.json")
    artifacts.extend(output_root_docs)
    outputs = {}
    for name in artifacts:
        outputs[name] = {"sha256": sha256_file(work_dir / name), "bytes": (work_dir / name).stat().st_size}
    build_doc = {
        "schema": SCHEMA,
        "tool": "tools/build-portable.py",
        "candidate_version": version,
        "candidate_directory": str(candidate_path),
        "candidate_release_json_sha256": candidate["release_json_sha256"],
        "candidate_public_key_sha256": candidate["public_key_sha256"],
        "runtime_source": str(runtime_dir),
        "platform_tools_source": str(adb_path),
        "license_dir": str(license_dir),
        "runtime": {
            "node": "v" + target_meta["node_version"],
            "python": target_meta["python_version"],
            "python_dist": runtime_meta["python"]["dist"].name,
            "adb": target_meta["adb_version"],
            "libusb": "runtime/lib/libusb-1.0.dylib",
            "archs": {
                "node": runtime_meta["node"]["archs"],
                "python": runtime_meta["python"]["archs"],
                "libusb": runtime_meta["libusb"]["archs"],
                "adb": runtime_meta["adb"]["archs"],
            },
        },
        "launchers": launchers,
        "workbench_zip_entries": zip_stats,
        "sanitized_smoke": {"ran": bool(args.smoke), "offline": smoke["offline"], "camera": smoke["camera"]},
        "portable_path_references": {"source": str(runtime_dir), "files": references},
        "limitations": {
            "skipped_dangling_symlinks": copied.get("skipped_dangling_symlinks", []),
            "note": "旧 runtime 自带的悬空符号链接被跳过；工作台不使用这些 EDL 入口。",
        },
        "inventory": {
            "files": inventory["totals"]["files"],
            "bytes": inventory["totals"]["bytes"],
            "sha256": sha256_file(work_dir / "portable-inventory.json"),
        },
        "outputs": outputs,
    }
    write(work_dir / "portable-build.json", encode(build_doc))

    candidate_target = work_dir / "candidate"
    shutil.copytree(candidate_path, candidate_target, symlinks=False)
    for name, meta in candidate["release"].get("artifacts", {}).items():
        copied_path = candidate_target / name
        if copied_path.is_file() and sha256_file(copied_path) != meta["sha256"]:
            raise BuildError("candidate copy changed %s" % name)
    if sha256_file(candidate_target / "release.json") != candidate["release_json_sha256"]:
        raise BuildError("candidate copy changed release.json")

    directories = ["candidate"]
    result = {
        "version": version,
        "output": None,
        "artifacts": artifacts + ["portable-build.json"],
        "directories": directories,
        "runtime": build_doc["runtime"],
        "smoke": build_doc["sanitized_smoke"],
        "inventory": build_doc["inventory"],
        "zip": outputs[zip_name],
        "dmg": outputs.get(dmg_name) if dmg_name else None,
    }
    return result


# ---------------------------------------------------------------------------
# CLI


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--candidate", required=True, help="verified local candidate directory (release.json + Workbench ZIP)")
    parser.add_argument("--runtime-dir", required=True, help="old portable runtime directory (node/python/site-packages/lib)")
    parser.add_argument("--output", help="new output directory (default: dist/portable/<version>)")
    parser.add_argument("--adb", help="bundled adb path (default: sibling platform-tools/adb of --runtime-dir)")
    parser.add_argument("--license-dir", help="directory with extra third-party license texts (default: third_party/portable)")
    parser.add_argument("--skip-dmg", action="store_true", help="do not build the DMG (non-macOS or quick checks)")
    parser.add_argument("--smoke", action="store_true", help="run sanitized-PATH offline and camera-launcher smoke tests")
    parser.add_argument("--self-check", action="store_true", help="validate inputs and print the resolved versions, write nothing")
    args = parser.parse_args(argv)
    if not args.license_dir and not DEFAULT_LICENSE_DIR.is_dir():
        args.license_dir = None
    try:
        result = build(args)
    except BuildError as error:
        print("build-portable: %s" % error, file=sys.stderr)
        return 1
    if args.self_check:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print("portable candidate: %s" % result["output"])
    runtime = result["runtime"]
    print("runtime: node %s (%s), python %s, adb %s (%s)"
          % (runtime["node"], ", ".join(runtime["archs"]["node"]), runtime["python"],
             runtime["adb"], ", ".join(runtime["archs"]["adb"])))
    print("zip: %s (%d bytes)" % ("Action5-Workbench-%s-macOS-Portable.zip" % result["version"], result["zip"]["bytes"]))
    if result["dmg"]:
        print("dmg: Action5-Workbench-%s-macOS-Portable.dmg (%d bytes)" % (result["version"], result["dmg"]["bytes"]))
    print("inventory: %d files / %d bytes" % (result["inventory"]["files"], result["inventory"]["bytes"]))
    if result["smoke"]["ran"]:
        offline = result["smoke"]["offline"]
        camera = result["smoke"]["camera"]
        print("smoke: offline ok (protocol %s, mode %s, defaults %s); camera launcher UI ok=%s"
              % (offline["protocol"], offline["mode"], "+".join(offline["default_selection"]), camera["ok"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
