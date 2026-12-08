#!/usr/bin/python3
"""Crop the stock DNG CFA to the photo-enhance L 4:3 / L 16:9 2x window.

This script is invoked only after the stock DNG writer has closed a completed
JPEG+RAW capture.  It never touches the original in place: the file is copied
to a sibling temporary file, cropped and patched, fsynced, and atomically
renamed over the original.  On any error the original is left untouched.
"""
import os
import struct
import sys
import tempfile

TAG_IMAGE_WIDTH = 256
TAG_IMAGE_LENGTH = 257
TAG_STRIP_OFFSETS = 273
TAG_ROWS_PER_STRIP = 278
TAG_STRIP_BYTE_COUNTS = 279
TAG_ACTIVE_AREA = 50829
TAG_DEFAULT_CROP_ORIGIN = 50719
TAG_DEFAULT_CROP_SIZE = 50720
TAG_EXIF_IFD = 34665
TAG_DIGITAL_ZOOM = 41988
TAG_FOCAL_35 = 41989

CROPS = {
    (8000, 4512): (2000, 1128, 4000, 2256),
}


def u16(data, offset, endian):
    return struct.unpack_from(endian + "H", data, offset)[0]


def u32(data, offset, endian):
    return struct.unpack_from(endian + "I", data, offset)[0]


def read_entries(data, offset, endian):
    if offset <= 0 or offset + 2 > len(data):
        raise ValueError("invalid IFD")
    count = u16(data, offset, endian)
    entries = {}
    for index in range(count):
        entry = offset + 2 + index * 12
        if entry + 12 > len(data):
            raise ValueError("invalid IFD entry")
        tag, kind, number = struct.unpack_from(endian + "HHI", data, entry)
        value = u32(data, entry + 8, endian)
        entries[tag] = (kind, number, value, entry)
    return entries


def find_raw_ifd(data, entries, endian):
    if 330 not in entries:
        raise ValueError("no SubIFD array")
    _, count, array, _ = entries[330]
    if count * 4 <= 4:
        pointers = [array]
    else:
        pointers = [u32(data, array + 4 * index, endian) for index in range(count)]
    for pointer in pointers:
        if pointer <= 0 or pointer >= len(data):
            continue
        sub = read_entries(data, pointer, endian)
        if 256 not in sub or 257 not in sub or 259 not in sub:
            continue
        width = sub[256][2]
        height = sub[257][2]
        if sub[259][2] == 1:
            return sub, width, height
    raise ValueError("no full-size CFA IFD")


def write_inline(file, entry, kind, value, endian):
    file.seek(entry + 8)
    if kind == 3:
        if value > 65535:
            raise ValueError("SHORT overflow")
        file.write(struct.pack(endian + "H", value) + b"\0\0")
    elif kind == 4:
        file.write(struct.pack(endian + "I", value))
    else:
        raise ValueError("unexpected inline tag type")


def patch_raw(file, raw, crop_width, crop_height, endian):
    def inline(tag, value):
        kind, number, _old, entry = raw[tag]
        if kind not in (3, 4) or number != 1:
            raise ValueError("unexpected raw tag %d" % tag)
        write_inline(file, entry, kind, value, endian)

    inline(TAG_IMAGE_WIDTH, crop_width)
    inline(TAG_IMAGE_LENGTH, crop_height)
    inline(TAG_STRIP_BYTE_COUNTS, crop_width * crop_height * 2)
    inline(TAG_ROWS_PER_STRIP, crop_height)
    if TAG_ACTIVE_AREA in raw:
        kind, number, offset, _entry = raw[TAG_ACTIVE_AREA]
        if kind != 4 or number != 4:
            raise ValueError("unexpected ActiveArea")
        file.seek(offset)
        file.write(struct.pack(endian + "4I", 0, 0, crop_height, crop_width))
    for tag, values in ((TAG_DEFAULT_CROP_ORIGIN, (0, 0)),
                        (TAG_DEFAULT_CROP_SIZE, (crop_width, crop_height))):
        if tag not in raw:
            continue
        kind, number, offset, _entry = raw[tag]
        if kind != 5 or number != 2:
            raise ValueError("unexpected crop tag %d" % tag)
        file.seek(offset)
        file.write(struct.pack(endian + "4I", values[0], 1, values[1], 1))


def patch_exif(data, file, entries, endian):
    if TAG_EXIF_IFD not in entries:
        return
    kind, number, offset, _entry = entries[TAG_EXIF_IFD]
    if kind != 4 or number != 1:
        return
    exif = read_entries(data, offset, endian)
    for tag, numerator, denominator in ((TAG_DIGITAL_ZOOM, 2, 1),):
        if tag not in exif:
            continue
        kind, number, offset, _entry = exif[tag]
        if kind == 5 and number == 1:
            file.seek(offset)
            file.write(struct.pack(endian + "II", numerator, denominator))
    if TAG_FOCAL_35 in exif:
        kind, number, _offset, entry = exif[TAG_FOCAL_35]
        if kind == 3 and number == 1:
            write_inline(file, entry, kind, 24, endian)


def crop_file(path):
    original_stat = os.stat(path)
    data = open(path, "rb").read()
    if data[:2] not in (b"II", b"MM"):
        raise ValueError("not a TIFF/DNG")
    endian = "<" if data[:2] == b"II" else ">"
    if u16(data, 2, endian) != 42:
        raise ValueError("not a TIFF/DNG")
    entries = read_entries(data, u32(data, 4, endian), endian)
    raw, width, height = find_raw_ifd(data, entries, endian)
    if (width, height) not in CROPS:
        # 0.4.14 scope is L16:9 only; L4:3 DNG stays full-frame.
        return
    x, y, crop_width, crop_height = CROPS[(width, height)]
    raw_offset = raw[TAG_STRIP_OFFSETS][2]
    raw_bytes = raw[TAG_STRIP_BYTE_COUNTS][2]
    if raw[TAG_STRIP_OFFSETS][0] != 4 or raw[TAG_STRIP_OFFSETS][1] != 1:
        raise ValueError("unsupported strip layout")
    if raw[TAG_STRIP_BYTE_COUNTS][0] != 4 or raw[TAG_STRIP_BYTE_COUNTS][1] != 1:
        raise ValueError("unsupported strip byte counts")
    row_bytes = width * 2
    crop_row_bytes = crop_width * 2
    if raw_bytes < row_bytes * height:
        raise ValueError("short CFA strip")
    if raw_offset + raw_bytes > len(data):
        raise ValueError("CFA strip exceeds file")
    fd, temporary = tempfile.mkstemp(prefix=".a5-dng-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
        with open(temporary, "r+b") as file:
            for row in range(crop_height):
                source = raw_offset + (y + row) * row_bytes + x * 2
                destination = raw_offset + row * crop_row_bytes
                file.seek(source)
                pixels = file.read(crop_row_bytes)
                if len(pixels) != crop_row_bytes:
                    raise IOError("short CFA read")
                file.seek(destination)
                file.write(pixels)
            patch_raw(file, raw, crop_width, crop_height, endian)
            patch_exif(data, file, entries, endian)
            if raw_offset + raw_bytes >= os.fstat(file.fileno()).st_size - 16:
                file.truncate(raw_offset + crop_height * crop_row_bytes)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, original_stat.st_mode)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: crop_dng_2x.py <path.DNG>")
    crop_file(sys.argv[1])
