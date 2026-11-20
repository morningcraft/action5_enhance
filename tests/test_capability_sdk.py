"""SD1 host tests for the native capability ABI and template.

These tests do not load a camera library and do not touch a device. They check:
  - the public header compiles and exposes the ABI constants;
  - the template builds for the ARM64 target when Zig is available;
  - the host-built template can be loaded with ctypes and its geometry slot
    returns bounded rectangles.
"""
import ctypes
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "foundation" / "sdk"
INCLUDE = SDK / "include"
TEMPLATE = SDK / "templates" / "native-capability"


class CapabilityInfo(ctypes.Structure):
    _fields_ = [("abi", ctypes.c_uint32), ("slots", ctypes.c_uint32),
                ("id", ctypes.c_char_p), ("version", ctypes.c_char_p)]


class GeometryRequest(ctypes.Structure):
    _fields_ = [("abi", ctypes.c_uint32), ("mode", ctypes.c_uint32),
                ("width", ctypes.c_uint32), ("height", ctypes.c_uint32)]


class GeometryResult(ctypes.Structure):
    _fields_ = [("abi", ctypes.c_uint32), ("x", ctypes.c_uint32),
                ("y", ctypes.c_uint32), ("width", ctypes.c_uint32),
                ("height", ctypes.c_uint32)]


def host_compiler():
    """Return a working C compiler command prefix.

    Prefer the project Zig toolchain: on some macOS hosts /usr/bin/cc is
    blocked by an unaccepted Xcode license, while Zig cc is self-contained.
    """
    override = os.environ.get("A5_HOST_CC")
    if override:
        return [override]
    zig = os.environ.get("A5_ZIG") or shutil.which("zig")
    if zig:
        return [zig, "cc"]
    compiler = shutil.which("cc")
    if compiler:
        return [compiler]
    raise unittest.SkipTest("no host C compiler")


def compile_host_template(output):
    subprocess.run([*host_compiler(), "-shared", "-fPIC", "-O2", "-Wall", "-Wextra",
                    "-I", str(INCLUDE), str(TEMPLATE / "src" / "example_slot.c"),
                    "-o", str(output)], check=True, capture_output=True, text=True)


class HeaderTests(unittest.TestCase):
    def test_header_compiles_and_declares_abi(self):
        compiler = host_compiler()
        source = (
            '#include "a5_capability.h"\n'
            'int main(void) {\n'
            '  A5CapabilityInfo info = {A5_CAPABILITY_ABI, A5_SLOT_ALL, "x", "1"};\n'
            '  return (A5_CAPABILITY_ABI == 1 && info.abi == 1 &&\n'
            '          A5_SLOT_PHOTO_GEOMETRY == (1u << 4)) ? 0 : 1;\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory(prefix="a5-sdk-header-") as folder:
            path = Path(folder) / "check.c"
            path.write_text(source)
            result = subprocess.run([*compiler, "-c", "-I", str(INCLUDE),
                                     str(path), "-o", str(Path(folder) / "check.o")],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('#define A5_CAPABILITY_API "a5-capability-sdk/v1"',
                      (INCLUDE / "a5_capability.h").read_text())

    def test_template_manifest_declares_one_slot(self):
        manifest = json.loads((TEMPLATE / "capability.json").read_text())
        self.assertEqual(manifest["api"], "a5-capability-sdk/v1")
        self.assertEqual(manifest["abi"], 1)
        self.assertEqual(manifest["slots"], ["photo-geometry"])
        self.assertEqual(manifest["library"], "liba5_cap_example.so")


class TemplateTests(unittest.TestCase):
    def test_host_template_geometry(self):
        with tempfile.TemporaryDirectory(prefix="a5-sdk-host-") as folder:
            library = Path(folder) / "liba5_cap_host.dylib"
            compile_host_template(library)
            lib = ctypes.CDLL(str(library))
            lib.a5_capability_info.restype = ctypes.POINTER(CapabilityInfo)
            info = lib.a5_capability_info().contents
            self.assertEqual(info.abi, 1)
            self.assertTrue(info.slots & (1 << 4))
            self.assertEqual(info.id, b"sdk-example-geometry")
            lib.a5_slot_photo_geometry.argtypes = [
                ctypes.POINTER(GeometryRequest), ctypes.POINTER(GeometryResult),
                ctypes.c_char_p, ctypes.c_size_t]
            lib.a5_slot_photo_geometry.restype = ctypes.c_int
            error = ctypes.create_string_buffer(64)
            cases = [
                (0, 7296, 5472, (0, 0, 7296, 5472)),
                (1, 7296, 5472, (1824, 1368, 3648, 2736)),
                (2, 7296, 5472, (912, 0, 5472, 5472)),
                (3, 7296, 5472, (0, 1210, 7296, 3052)),
            ]
            for mode, width, height, expected in cases:
                request = GeometryRequest(1, mode, width, height)
                result = GeometryResult(1)
                code = lib.a5_slot_photo_geometry(
                    ctypes.byref(request), ctypes.byref(result), error, len(error))
                self.assertEqual(code, 0, error.value)
                self.assertEqual((result.x, result.y, result.width, result.height),
                                 expected)
            bad = GeometryRequest(2, 0, 7296, 5472)
            result = GeometryResult(1)
            self.assertNotEqual(lib.a5_slot_photo_geometry(
                ctypes.byref(bad), ctypes.byref(result), error, len(error)), 0)
            self.assertIn(b"ABI", error.value)

    def test_arm64_template_build(self):
        zig = os.environ.get("A5_ZIG") or shutil.which("zig")
        if not zig:
            self.skipTest("no Zig toolchain available")
        with tempfile.TemporaryDirectory(prefix="a5-sdk-arm64-") as folder:
            output = Path(folder) / "build"
            result = subprocess.run(["sh", str(TEMPLATE / "build.sh"), str(output)],
                                    env={**os.environ, "ZIG": zig},
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            library = output / "liba5_cap_example.so"
            self.assertTrue(library.is_file())
            data = library.read_bytes()
            self.assertEqual(data[:4], b"\x7fELF")
            # ELF64 little-endian e_machine at offset 18.
            self.assertEqual(struct.unpack_from("<H", data, 18)[0], 183)


if __name__ == "__main__":
    unittest.main()
