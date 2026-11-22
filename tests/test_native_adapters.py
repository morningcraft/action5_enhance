"""Offline tests for the Foundation-owned C adapter boundary."""
import ctypes
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_capability_sdk import ROOT, host_compiler


PROJECT_ZIG = Path('/Users/raven/zig/zig-aarch64-macos-0.16.0/zig')


def adapter_compiler():
    """Avoid the host Xcode compiler; this project pins Zig 0.16.0."""
    zig = os.environ.get('A5_ZIG')
    if zig:
        return [zig, 'cc']
    if PROJECT_ZIG.is_file():
        return [str(PROJECT_ZIG), 'cc']
    return host_compiler()


class Frame(ctypes.Structure):
    _fields_ = [('abi', ctypes.c_uint32), ('role', ctypes.c_uint32),
                ('display', ctypes.c_uint32), ('state', ctypes.c_uint32),
                ('width', ctypes.c_uint32), ('height', ctypes.c_uint32),
                ('pixel_format', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_uint8)),
                ('size', ctypes.c_size_t), ('row_stride', ctypes.c_size_t)]


class Result(ctypes.Structure):
    _fields_ = [('abi', ctypes.c_uint32), ('applied', ctypes.c_uint32),
                ('data', ctypes.POINTER(ctypes.c_uint8)), ('size', ctypes.c_size_t),
                ('status', ctypes.c_int32)]


class Jpeg(ctypes.Structure):
    _fields_ = [('abi', ctypes.c_uint32), ('role', ctypes.c_uint32), ('state', ctypes.c_uint32),
                ('width', ctypes.c_uint32), ('height', ctypes.c_uint32), ('container', ctypes.c_uint32),
                ('data', ctypes.POINTER(ctypes.c_uint8)), ('size', ctypes.c_size_t),
                ('metadata_json', ctypes.c_char_p)]


class GeometryRequest(ctypes.Structure):
    _fields_ = [('abi', ctypes.c_uint32), ('mode', ctypes.c_uint32),
                ('width', ctypes.c_uint32), ('height', ctypes.c_uint32)]


class GeometryResult(ctypes.Structure):
    _fields_ = [('abi', ctypes.c_uint32), ('x', ctypes.c_uint32), ('y', ctypes.c_uint32),
                ('width', ctypes.c_uint32), ('height', ctypes.c_uint32)]


STUB = r'''
#include "a5_foundation_slots.h"
#include <string.h>
int stub_mode, preview_calls, jpeg_calls, geometry_calls;
int a5_foundation_preview(A5FoundationSession *s, A5PreviewRequest *r) {
  (void)s; ++preview_calls;
  if (stub_mode == 2) return A5_EBUSY;
  if (stub_mode == 3) return A5_EINTERNAL;
  if (stub_mode == 4) { r->out_size = r->out_capacity + 1; return A5_OK; }
  memcpy(r->out, r->data, r->size); r->out[0] = 77; r->out_size = r->size; return A5_OK;
}
int a5_foundation_jpeg(A5FoundationSession *s, A5JpegRequest *r) {
  (void)s; ++jpeg_calls;
  if (stub_mode == 2) return A5_EBUSY;
  if (stub_mode == 3) return A5_EINTERNAL;
  if (stub_mode == 4) { r->out_size = r->out_capacity + 1; return A5_OK; }
  memcpy(r->out, r->data, r->size); r->out[0] = 88; r->out_size = r->size; return A5_OK;
}
int a5_foundation_geometry(A5FoundationSession *s, const A5GeometryRequest *r, A5GeometryResult *o) {
  (void)s; ++geometry_calls;
  if (stub_mode == 2) return A5_EBUSY;
  if (stub_mode == 3) return A5_EINTERNAL;
  if (stub_mode == 4) { o->x = r->width; o->y = 0; o->width = 1; o->height = 1; return A5_OK; }
  *o = (A5GeometryResult){1, 1, 1, r->width - 2, r->height - 2}; return A5_OK;
}
'''


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='a5-adapter-tests-')
        source = Path(cls.temp.name) / 'stub.c'; source.write_text(STUB)
        cls.library = Path(cls.temp.name) / 'adapter.dylib'
        subprocess.run([*adapter_compiler(), '-shared', '-fPIC', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I', str(ROOT / 'foundation/sdk/include'),
                        str(ROOT / 'foundation/runtime/capability_adapters.c'), str(source),
                        '-o', str(cls.library)], check=True, capture_output=True, text=True)
        cls.lib = ctypes.CDLL(str(cls.library))
        cls.lib.a5_adapter_preview.argtypes = [ctypes.c_void_p, ctypes.POINTER(Frame),
            ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t, ctypes.POINTER(Result)]
        cls.lib.a5_adapter_preview.restype = ctypes.c_int
        cls.lib.a5_adapter_jpeg.argtypes = [ctypes.c_void_p, ctypes.POINTER(Jpeg),
            ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t, ctypes.POINTER(Result)]
        cls.lib.a5_adapter_jpeg.restype = ctypes.c_int
        cls.lib.a5_adapter_geometry.argtypes = [ctypes.c_void_p, ctypes.POINTER(GeometryRequest),
            ctypes.POINTER(GeometryResult), ctypes.POINTER(GeometryResult)]
        cls.lib.a5_adapter_geometry.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        for name in ('stub_mode', 'preview_calls', 'jpeg_calls', 'geometry_calls'):
            ctypes.c_int.in_dll(self.lib, name).value = 0

    def frame(self, data):
        return Frame(1, 1, 0, 1, 2, 2, 2, data, 16, 8)

    def test_preview_only_calls_foundation_for_known_live_display_copy(self):
        source = (ctypes.c_uint8 * 16)(*range(16)); scratch = (ctypes.c_uint8 * 16)()
        frame = self.frame(source); frame.role = 2
        result = Result()
        self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), scratch, 16, ctypes.byref(result)), -1)
        self.assertEqual(ctypes.c_int.in_dll(self.lib, 'preview_calls').value, 0)
        self.assertEqual(bytes(source), bytes(range(16)))
        self.assertEqual((result.applied, result.size, result.status), (0, 16, -1))
        frame.role = 1; frame.display = 1
        self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), scratch, 16, ctypes.byref(result)), 0)
        self.assertEqual((result.applied, result.size, result.data[0]), (1, 16, 77))
        self.assertEqual(bytes(source), bytes(range(16)))
        self.assertEqual(ctypes.c_int.in_dll(self.lib, 'preview_calls').value, 1)
        frame.display = 2
        self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), scratch, 16, ctypes.byref(result)), -1)
        self.assertEqual(ctypes.c_int.in_dll(self.lib, 'preview_calls').value, 1)

    def test_preview_success_and_busy_crash_sizefault_all_preserve_source(self):
        source = (ctypes.c_uint8 * 16)(*range(16)); original = bytes(source)
        scratch = (ctypes.c_uint8 * 16)(); frame = self.frame(source); result = Result()
        self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), scratch, 16, ctypes.byref(result)), 0)
        self.assertEqual((result.applied, result.size, result.status, result.data[0]), (1, 16, 0, 77))
        self.assertEqual(bytes(source), original)
        for mode, expected in ((2, -2), (3, -6), (4, -6)):
            ctypes.c_int.in_dll(self.lib, 'stub_mode').value = mode
            self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), scratch, 16, ctypes.byref(result)), expected)
            self.assertEqual((result.applied, result.size, result.status), (0, 16, expected))
            self.assertEqual(bytes(source), original)

    def test_preview_rejects_padded_and_alias_before_sdk(self):
        source = (ctypes.c_uint8 * 16)(*range(16)); frame = self.frame(source); result = Result()
        frame.row_stride = 12
        self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), source, 16, ctypes.byref(result)), -1)
        self.assertEqual(ctypes.c_int.in_dll(self.lib, 'preview_calls').value, 0)
        frame.row_stride = 8
        self.assertEqual(self.lib.a5_adapter_preview(None, ctypes.byref(frame), source, 16, ctypes.byref(result)), -1)
        self.assertEqual(ctypes.c_int.in_dll(self.lib, 'preview_calls').value, 0)

    def test_jpeg_only_accepts_standalone_photo_return_and_falls_back(self):
        source = (ctypes.c_uint8 * 8)(*range(8)); scratch = (ctypes.c_uint8 * 8)(); result = Result()
        jpeg = Jpeg(1, 4, 1, 10, 10, 2, source, 8, None)
        self.assertEqual(self.lib.a5_adapter_jpeg(None, ctypes.byref(jpeg), scratch, 8, ctypes.byref(result)), -1)
        self.assertEqual(ctypes.c_int.in_dll(self.lib, 'jpeg_calls').value, 0)
        jpeg.container = 1
        self.assertEqual(self.lib.a5_adapter_jpeg(None, ctypes.byref(jpeg), scratch, 8, ctypes.byref(result)), 0)
        self.assertEqual((result.applied, result.data[0]), (1, 88))
        ctypes.c_int.in_dll(self.lib, 'stub_mode').value = 3
        self.assertEqual(self.lib.a5_adapter_jpeg(None, ctypes.byref(jpeg), scratch, 8, ctypes.byref(result)), -6)
        self.assertEqual((result.applied, result.size, result.status), (0, 8, -6))

    def test_geometry_uses_stock_on_busy_crash_or_invalid_native_rectangle(self):
        request = GeometryRequest(1, 0, 100, 80); stock = GeometryResult(1, 0, 0, 100, 80); out = GeometryResult()
        self.assertEqual(self.lib.a5_adapter_geometry(None, ctypes.byref(request), ctypes.byref(stock), ctypes.byref(out)), 0)
        self.assertEqual((out.x, out.y, out.width, out.height), (1, 1, 98, 78))
        for mode, expected in ((2, -2), (3, -6), (4, -6)):
            ctypes.c_int.in_dll(self.lib, 'stub_mode').value = mode
            self.assertEqual(self.lib.a5_adapter_geometry(None, ctypes.byref(request), ctypes.byref(stock), ctypes.byref(out)), expected)
            self.assertEqual((out.x, out.y, out.width, out.height), (0, 0, 100, 80))


class PreviewMarkerTests(unittest.TestCase):
    def test_host_and_arm64_example_builds(self):
        source = ROOT / 'examples/example-preview-marker/src/preview_marker.c'
        with tempfile.TemporaryDirectory(prefix='a5-preview-example-') as folder:
            host = Path(folder) / 'marker.dylib'
            result = subprocess.run([*adapter_compiler(), '-shared', '-fPIC', '-O2', '-Wall', '-Wextra', '-Werror',
                                     '-I', str(ROOT / 'foundation/sdk/include'), str(source), '-o', str(host)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            library = ctypes.CDLL(str(host))
            library.a5_slot_preview_frame.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
            library.a5_slot_preview_frame.restype = ctypes.c_int
            source_bytes = (ctypes.c_uint8 * 16)(*range(16)); output = (ctypes.c_uint8 * 16)()
            request_type = type('PreviewRequest', (ctypes.Structure,), {'_fields_': [
                ('abi', ctypes.c_uint32), ('width', ctypes.c_uint32), ('height', ctypes.c_uint32),
                ('pixel_format', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_uint8)),
                ('size', ctypes.c_size_t), ('out', ctypes.POINTER(ctypes.c_uint8)),
                ('out_capacity', ctypes.c_size_t), ('out_size', ctypes.c_size_t)]})
            request = request_type(1, 2, 2, 2, source_bytes, 16, output, 16, 0)
            error = ctypes.create_string_buffer(64)
            self.assertEqual(library.a5_slot_preview_frame(ctypes.byref(request), error, len(error)), 0)
            self.assertEqual(bytes(source_bytes), bytes(range(16)))
            self.assertEqual(bytes(output), bytes((0, 255, 255, 255)) * 4)
            self.assertEqual(request.out_size, 16)
            zig = PROJECT_ZIG
            if zig.is_file():
                arm = Path(folder) / 'marker.so'
                result = subprocess.run([str(zig), 'cc', '-target', 'aarch64-linux-musl', '-shared', '-fPIC', '-O2',
                                         '-I', str(ROOT / 'foundation/sdk/include'), str(source), '-o', str(arm)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(arm.read_bytes()[:4], b'\x7fELF')


if __name__ == '__main__':
    unittest.main()
