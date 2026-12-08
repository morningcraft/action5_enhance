"""Host-only geometry test for the L 16:9 2x crop.

This reads the same header the camera preload builds; it does not load a
camera library, execute DJI code, or touch a device.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PHOTO = ROOT / "capabilities" / "photo-enhance"
STANDALONE = PHOTO / "standalone_2x"


def host_compiler():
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


class L1692xGeometryTests(unittest.TestCase):
    def test_geometry_and_source_size(self):
        source = (
            '#include <assert.h>\n'
            '#include "photo_geometry.h"\n'
            'int main(void) {\n'
            '  A5Nv12Window w = a5_photo_geometry(A5_PHOTO_L169_2X).window;\n'
            '  assert(w.x == 2000 && w.y == 1128 && w.width == 4000 && w.height == 2256);\n'
            '  assert(a5_photo_is_2x(A5_PHOTO_2X) && a5_photo_is_2x(A5_PHOTO_L169_2X));\n'
            '  unsigned sw = 0, sh = 0;\n'
            '  a5_photo_source_size(A5_PHOTO_L169_2X, &sw, &sh);\n'
            '  assert(sw == 8000 && sh == 4512);\n'
            '  return 0;\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory(prefix="a5-l169-geometry-") as folder:
            path = Path(folder) / "check.c"
            binary = Path(folder) / "check"
            path.write_text(source)
            subprocess.run([*host_compiler(), "-std=c11", "-I", str(STANDALONE),
                            "-I", str(PHOTO), str(path), "-o", str(binary)],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(binary)], check=True, capture_output=True, text=True)
