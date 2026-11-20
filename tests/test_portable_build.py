#!/usr/bin/env python3
"""Tests for the zero-install portable Workbench builder.

The fast unit tests always run.  The integration tests build a real portable
candidate (without the DMG) from an already verified candidate directory and
the old portable runtime; they are skipped when ``A5_PORTABLE_RUNTIME`` is not
set or the candidate/runtime paths do not exist::

    A5_PORTABLE_RUNTIME="/path/to/old/runtime" \
        python3 -B -m unittest tests.test_portable_build -v

The optional ``A5_PORTABLE_CANDIDATE`` and ``A5_PORTABLE_ADB`` variables
override the candidate directory and the bundled adb path.  The integration
build is written to a temporary directory and removed afterwards; the frozen
rc.5 candidate is never touched.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "build-portable.py"
CANDIDATE = Path(os.environ.get("A5_PORTABLE_CANDIDATE", str(ROOT / "dist/m6/Action5-1.0.0-rc.5")))
try:
    CANDIDATE_VERSION = json.loads((CANDIDATE / "release.json").read_text())["workbench"]
except (OSError, KeyError, ValueError):
    CANDIDATE_VERSION = "1.0.0-rc.5"
RUNTIME = Path(os.environ["A5_PORTABLE_RUNTIME"]) if os.environ.get("A5_PORTABLE_RUNTIME") else None
ADB = Path(os.environ.get("A5_PORTABLE_ADB", str(RUNTIME.parent / "platform-tools" / "adb"))) if RUNTIME else None
FINAL_OUTPUT = ROOT / "dist" / "portable" / os.environ.get("A5_PORTABLE_FINAL_VERSION", CANDIDATE_VERSION)
CLEAN_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def _load_builder():
    spec = importlib.util.spec_from_file_location("a5_build_portable", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["a5_build_portable"] = module
    spec.loader.exec_module(module)
    return module


BUILDER = _load_builder()


def _sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _zip_member_sha(archive, name):
    digest = hashlib.sha256()
    with archive.open(name) as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_with_modes(zip_path, destination):
    destination = Path(destination)
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            target = destination / info.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, open(target, "wb") as handle:
                shutil.copyfileobj(source, handle)
            mode = (info.external_attr >> 16) & 0o777
            target.chmod(mode or 0o644)
    return destination


class MachOArchitectureTests(unittest.TestCase):
    """The build host has no Xcode license, so the builder parses Mach-O itself."""

    def _write(self, data):
        handle = tempfile.NamedTemporaryFile(delete=False)
        handle.write(data)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return Path(handle.name)

    @staticmethod
    def _thin(cpu):
        return b"\xcf\xfa\xed\xfe" + int(cpu).to_bytes(4, "little") + b"\x00" * 28

    @staticmethod
    def _fat(cpus):
        data = b"\xca\xfe\xba\xbe" + len(cpus).to_bytes(4, "big")
        for index, cpu in enumerate(cpus):
            data += int(cpu).to_bytes(4, "big") + b"\x00" * 4
            data += (4096 + index).to_bytes(4, "big") + (128).to_bytes(4, "big") + (0).to_bytes(4, "big")
        return data

    def test_thin_arm64(self):
        self.assertEqual(BUILDER.macho_archs(self._write(self._thin(0x0100000C))), {"arm64"})

    def test_thin_x86_64(self):
        self.assertEqual(BUILDER.macho_archs(self._write(self._thin(0x01000007))), {"x86_64"})

    def test_universal_binary(self):
        self.assertEqual(BUILDER.macho_archs(self._write(self._fat([0x01000007, 0x0100000C]))), {"x86_64", "arm64"})

    def test_unknown_magic(self):
        self.assertEqual(BUILDER.macho_archs(self._write(b"\x00\x00\x00\x00" + b"\x00" * 16)), set())

    def test_require_arm64_rejects_intel_only(self):
        path = self._write(self._thin(0x01000007))
        with self.assertRaises(BUILDER.BuildError):
            BUILDER.require_arm64(path, "fixture")


class PythonDiscoveryTests(unittest.TestCase):
    def test_prefers_real_distribution_over_symlink(self):
        root = Path(tempfile.mkdtemp(prefix="a5-python-discovery-"))
        self.addCleanup(shutil.rmtree, root)
        real = root / "python" / "cpython-3.12.13-macos-aarch64-none"
        (real / "bin").mkdir(parents=True)
        (real / "lib").mkdir()
        (real / "bin" / "python3").write_bytes(b"fixture")
        alias = root / "python" / "cpython-3.12-macos-aarch64-none"
        alias.symlink_to(real)
        dist, binary = BUILDER.find_python_dist(root)
        self.assertEqual(dist.resolve(), real.resolve())
        self.assertEqual(binary.resolve(), (real / "bin" / "python3").resolve())

    def test_missing_python_fails(self):
        root = Path(tempfile.mkdtemp(prefix="a5-python-missing-"))
        self.addCleanup(shutil.rmtree, root)
        with self.assertRaises(BUILDER.BuildError):
            BUILDER.find_python_dist(root)

    def test_missing_runtime_is_reported(self):
        root = Path(tempfile.mkdtemp(prefix="a5-runtime-missing-"))
        self.addCleanup(shutil.rmtree, root)
        with self.assertRaises(BUILDER.BuildError):
            BUILDER.validate_source_runtime(root, root / "platform-tools" / "adb")


class CandidateFormatTests(unittest.TestCase):
    def test_candidate_manifest_shape_if_present(self):
        release_path = CANDIDATE / "release.json"
        if not release_path.is_file():
            self.skipTest("candidate release.json not present")
        release = json.loads(release_path.read_text(encoding="utf-8"))
        self.assertEqual(release["workbench"], CANDIDATE_VERSION)
        self.assertIn("Action5-Workbench-%s-macOS.zip" % CANDIDATE_VERSION, release["artifacts"])
        self.assertEqual({item["id"] for item in release["packages"]},
                         {"foundation", "a5CLI", "photo-enhance", "devtools-ui"})
        self.assertEqual((CANDIDATE / "release.json.sig").stat().st_size, 64)


@unittest.skipUnless(
    RUNTIME is not None and RUNTIME.is_dir() and CANDIDATE.is_dir() and ADB is not None and ADB.is_file(),
    "set A5_PORTABLE_RUNTIME (and optionally A5_PORTABLE_CANDIDATE) to run the portable build integration tests",
)
class PortableBuildIntegrationTests(unittest.TestCase):
    """Build one real portable tree (ZIP, no DMG) and inspect it end to end."""

    @classmethod
    def setUpClass(cls):
        cls.temp = Path(tempfile.mkdtemp(prefix="a5-portable-integration-"))
        cls.output = cls.temp / "out"
        cls.extracted = cls.temp / "extracted"
        command = [
            sys.executable, str(TOOL), "--candidate", str(CANDIDATE),
            "--runtime-dir", str(RUNTIME), "--output", str(cls.output),
            "--skip-dmg", "--smoke",
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=900)
        if result.returncode:
            raise AssertionError("portable build failed:\n%s\n%s" % (result.stdout, result.stderr))
        cls.build = json.loads((cls.output / "portable-build.json").read_text(encoding="utf-8"))
        cls.inventory = json.loads((cls.output / "portable-inventory.json").read_text(encoding="utf-8"))
        cls.smoke = json.loads((cls.output / "portable-smoke.json").read_text(encoding="utf-8"))
        cls.zip_path = None
        for name in cls.build["outputs"]:
            if name.endswith("-macOS-Portable.zip"):
                cls.zip_path = cls.output / name
                break
        _extract_with_modes(cls.zip_path, cls.extracted)
        cls.tree = cls.extracted / "Action5-Workbench"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp, ignore_errors=True)

    # -- runtime ---------------------------------------------------------
    def test_runtime_binaries_exist_are_arm64_and_versioned(self):
        runtime = self.inventory["runtime"]["components"]
        self.assertEqual(runtime["node"]["version"], "v" + self.build["runtime"]["node"].lstrip("v"))
        self.assertEqual(runtime["python"]["version"], self.build["runtime"]["python"])
        self.assertIn("arm64", runtime["node"]["archs"])
        self.assertIn("arm64", runtime["python"]["archs"])
        self.assertIn("arm64", runtime["libusb"]["archs"])
        self.assertIn("arm64", runtime["adb"]["archs"])
        for relative in ("runtime/node/bin/node", "runtime/lib/libusb-1.0.dylib", "platform-tools/adb"):
            self.assertTrue((self.tree / relative).is_file(), relative)
        self.assertIn("arm64", BUILDER.macho_archs(self.tree / "runtime/node/bin/node"))
        self.assertIn("arm64", BUILDER.macho_archs(self.tree / "platform-tools/adb"))
        self.assertIn("arm64", BUILDER.macho_archs(self.tree / "runtime/lib/libusb-1.0.dylib"))

    def test_bundled_python_relocates_and_loads_bundled_libusb(self):
        validation = self.inventory["validation"]
        self.assertTrue(validation["python_prefix"].startswith("runtime/python/"))
        self.assertEqual(validation["pyusb_libusb"], "runtime/lib/libusb-1.0.dylib")
        self.assertIn("edlclient", validation["imported_python_modules"])
        self.assertIn("pyusb", validation["imported_python_modules"])

    # -- inventory -------------------------------------------------------
    def test_inventory_matches_zip_members(self):
        files = self.inventory["files"]
        self.assertEqual(self.inventory["totals"]["files"], len(files))
        with zipfile.ZipFile(self.zip_path) as archive:
            names = archive.namelist()
            self.assertTrue(names)
            self.assertFalse([name for name in names if name.endswith(".DS_Store")])
            self.assertEqual(len(names), len(files))
            for name in names:
                relative = name.split("Action5-Workbench/", 1)[1]
                self.assertIn(relative, files)
                self.assertEqual(_zip_member_sha(archive, name), files[relative]["sha256"], relative)
        self.assertEqual(self.build["inventory"]["sha256"], _sha(self.output / "portable-inventory.json"))

    def test_inventory_has_source_and_license_pointers(self):
        files = self.inventory["files"]
        licenses = self.inventory["licenses"]
        for relative, entry in files.items():
            self.assertIn(entry["license"], licenses, relative)
            self.assertTrue(entry["source"], relative)
            self.assertEqual(entry["bytes"], (self.tree / relative).stat().st_size)
        self.assertTrue(files["runtime/node/bin/node"]["source"].startswith("runtime-dir:node/"))
        self.assertTrue(files["workbench/local-server.mjs"]["source"].startswith("candidate:"))
        self.assertTrue(files["workbench/Start-Offline.command"]["source"].startswith("generated:"))
        for key in ("node", "python", "libusb", "adb", "pyusb", "edlclient"):
            self.assertIn(key, licenses)
            self.assertTrue(licenses[key]["text_path"], key)
            self.assertTrue((self.tree / licenses[key]["text_path"]).exists(), key)

    def test_third_party_file_lists_every_component(self):
        text = (self.output / "THIRD_PARTY_PORTABLE.md").read_text(encoding="utf-8")
        for name in ("Node.js", "CPython", "libusb", "Android Debug Bridge", "PyUSB", "edlclient"):
            self.assertIn(name, text)
        self.assertIn(self.build["runtime"]["node"], text)
        self.assertIn(self.build["runtime"]["python"], text)

    def test_no_stale_runtime_paths_except_documented_sysconfig(self):
        stale = self.inventory["portable_path_references"]["files"]
        self.assertTrue(all("_sysconfigdata__darwin_darwin.py" in name for name in stale), stale)
        with zipfile.ZipFile(self.zip_path) as archive:
            for name in archive.namelist():
                if "/site-packages/bin/" not in name:
                    continue
                text = archive.read(name).decode("utf-8", "replace")
                self.assertNotIn("/action_reverse/", text, name)
                self.assertIn("$(realpath", text, name)

    # -- launchers -------------------------------------------------------
    def test_launchers_are_executable_and_use_bundled_runtime(self):
        offline = self.tree / "workbench/Start-Offline.command"
        camera = self.tree / "workbench/Start-Camera.command"
        menu = self.tree / "workbench/Start-Menu.command"
        env_file = self.tree / "workbench/portable-env.sh"
        for path in (offline, camera, menu):
            self.assertTrue(path.is_file())
            self.assertTrue(os.access(path, os.X_OK), path)
        text = offline.read_text(encoding="utf-8")
        for token in ("A5_PYTHON", "A5_NODE", "portable-env.sh", "--fixture", "--trust-key"):
            self.assertIn(token, text)
        self.assertNotIn("\npython3 ", text)
        self.assertNotIn("\nnode ", text)
        camera_text = camera.read_text(encoding="utf-8")
        self.assertIn("--camera", camera_text)
        self.assertIn("A5_NODE", camera_text)
        env_text = env_file.read_text(encoding="utf-8")
        for token in ('export PATH="$A5_RUNTIME/node/bin:$A5_ADB_DIR:', 'export PYTHONPATH="$A5_RUNTIME/site-packages"',
                      'export DYLD_LIBRARY_PATH="$A5_RUNTIME/lib"', "A5_PYTHON="):
            self.assertIn(token, env_text)
        menu_text = (self.tree / "workbench/Start-Menu.command").read_text(encoding="utf-8")
        self.assertIn("Start-Offline.command", menu_text)
        self.assertIn("Start-Camera.command", menu_text)

    # -- sanitized-PATH behavior ----------------------------------------
    def test_build_smoke_used_sanitized_path_and_defaults(self):
        self.assertEqual(self.smoke["sanitized_path"], CLEAN_PATH)
        offline = self.smoke["offline"]
        self.assertTrue(offline["ok"])
        self.assertEqual(offline["protocol"], 2)
        self.assertEqual(offline["mode"], "fixture")
        self.assertEqual(offline["default_selection"], ["foundation", "a5CLI"])
        self.assertEqual(offline["available"], ["a5CLI", "foundation"])
        self.assertEqual(offline["plan_after"], {"foundation": "0.4.2", "a5CLI": "0.4.0"})
        camera = self.smoke["camera"]
        self.assertTrue(camera["ok"])
        self.assertTrue(camera["camera_api_not_exercised"])

    def test_sanitized_offline_smoke_from_extracted_zip(self):
        work = self.temp / "smoke-extracted"
        work.mkdir()
        result = BUILDER.smoke_offline(self.tree, work)
        self.assertTrue(result["ok"])
        self.assertEqual(result["protocol"], 2)
        self.assertEqual(result["mode"], "fixture")
        self.assertEqual(result["default_selection"], ["foundation", "a5CLI"])

    def test_sanitized_camera_launcher_from_extracted_zip(self):
        work = self.temp / "smoke-camera"
        work.mkdir()
        result = BUILDER.smoke_camera(self.tree, work)
        self.assertTrue(result["ok"])
        self.assertGreater(result["ui_html_bytes"], 1000)

    # -- frozen candidate ------------------------------------------------
    def test_candidate_copy_is_byte_identical_and_original_untouched(self):
        copy = self.output / "candidate"
        source_names = {path.name for path in CANDIDATE.iterdir() if path.is_file()}
        self.assertTrue(source_names)
        for name in source_names:
            self.assertTrue((copy / name).is_file(), name)
            self.assertEqual(_sha(copy / name), _sha(CANDIDATE / name), name)
        release = json.loads((CANDIDATE / "release.json").read_text(encoding="utf-8"))
        for name, meta in release["artifacts"].items():
            self.assertEqual(_sha(CANDIDATE / name), meta["sha256"], name)
        self.assertEqual(self.inventory["candidate"]["release_json_sha256"], _sha(CANDIDATE / "release.json"))
        self.assertTrue(self.inventory["candidate"]["release_json_signature_verified"])

    def test_portable_outputs_do_not_overwrite_candidate(self):
        self.assertFalse((CANDIDATE / "portable-inventory.json").exists())
        self.assertFalse((CANDIDATE / ("Action5-Workbench-%s-macOS-Portable.zip" % CANDIDATE_VERSION)).exists())
        self.assertNotEqual(CANDIDATE.resolve(), self.output.resolve())


@unittest.skipUnless(
    RUNTIME is not None and RUNTIME.is_dir() and CANDIDATE.is_dir() and ADB is not None and ADB.is_file(),
    "set A5_PORTABLE_RUNTIME to run the CLI self-check",
)
class CliSelfCheckTests(unittest.TestCase):
    def test_self_check_reports_runtime_without_writing(self):
        before = sorted(path.name for path in (ROOT / "dist" / "portable").glob("*")) if (ROOT / "dist" / "portable").is_dir() else []
        result = subprocess.run(
            [sys.executable, str(TOOL), "--candidate", str(CANDIDATE),
             "--runtime-dir", str(RUNTIME), "--adb", str(ADB), "--self-check"],
            capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["candidate"]["version"], CANDIDATE_VERSION)
        self.assertRegex(payload["runtime"]["node"], r"^v22\.")
        self.assertRegex(payload["runtime"]["python"], r"^3\.12\.")
        self.assertIn("arm64", payload["runtime"]["adb_archs"])
        after = sorted(path.name for path in (ROOT / "dist" / "portable").glob("*")) if (ROOT / "dist" / "portable").is_dir() else []
        self.assertEqual(before, after)

    def test_help_is_available(self):
        result = subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0)
        self.assertIn("--runtime-dir", result.stdout)
        self.assertIn("--smoke", result.stdout)


@unittest.skipUnless(FINAL_OUTPUT.is_dir(), "portable candidate has not been built in this workspace")
class FinalPortableCandidateTests(unittest.TestCase):
    """Verify the checked-in-built portable candidate when it exists."""

    @classmethod
    def setUpClass(cls):
        cls.build = json.loads((FINAL_OUTPUT / "portable-build.json").read_text(encoding="utf-8"))
        cls.inventory = json.loads((FINAL_OUTPUT / "portable-inventory.json").read_text(encoding="utf-8"))
        cls.smoke = json.loads((FINAL_OUTPUT / "portable-smoke.json").read_text(encoding="utf-8"))
        cls.zip_path = next(FINAL_OUTPUT / name for name in cls.build["outputs"] if name.endswith("Portable.zip"))
        cls.dmg_path = next((FINAL_OUTPUT / name for name in cls.build["outputs"] if name.endswith("Portable.dmg")), None)

    def test_sha256sums_covers_output_tree(self):
        sums = {}
        for line in (FINAL_OUTPUT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            sums[name] = digest
        actual = {
            path.relative_to(FINAL_OUTPUT).as_posix()
            for path in FINAL_OUTPUT.rglob("*")
            if path.is_file() and path.relative_to(FINAL_OUTPUT).as_posix() != "SHA256SUMS"
        }
        self.assertEqual(set(sums), actual)
        for name, digest in sums.items():
            self.assertEqual(_sha(FINAL_OUTPUT / name), digest, name)

    def test_zip_and_dmg_match_build_manifest(self):
        for name in ("Portable.zip",):
            artifact = next(FINAL_OUTPUT / key for key in self.build["outputs"] if key.endswith(name))
            self.assertEqual(_sha(artifact), self.build["outputs"][artifact.name]["sha256"])
        if self.dmg_path is not None and self.dmg_path.is_file():
            self.assertEqual(_sha(self.dmg_path), self.build["outputs"][self.dmg_path.name]["sha256"])

    def test_inventory_matches_final_zip(self):
        files = self.inventory["files"]
        with zipfile.ZipFile(self.zip_path) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), len(files))
            for name in names:
                relative = name.split("Action5-Workbench/", 1)[1]
                self.assertEqual(_zip_member_sha(archive, name), files[relative]["sha256"], relative)

    def test_final_smoke_record_used_sanitized_path(self):
        self.assertEqual(self.smoke["sanitized_path"], CLEAN_PATH)
        self.assertTrue(self.smoke["offline"]["ok"])
        self.assertTrue(self.smoke["camera"]["ok"])
        self.assertEqual(self.smoke["offline"]["default_selection"], ["foundation", "a5CLI"])


if __name__ == "__main__":
    unittest.main()
