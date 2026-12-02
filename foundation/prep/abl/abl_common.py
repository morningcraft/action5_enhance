#!/usr/bin/env python3
"""Shared primitives for DJI Action 5 Pro ABL (`abl.elf`) host-side tooling.

Everything here is *offline file analysis*: no device / adb / EDL access.

Image model (verified against the stock 10.00.16.13 abl.elf and three 1 MiB
partition dumps during the original offline reverse-engineering session):

  1 MiB partitions (abl_a / abl_b / abl-factory.img)
    [0x00000 .. ELF_len)          : ELF32 LE (EM_ARM, 3 program headers)
    [ELF_len .. 0x100000)         : 0x00 padding (835784 bytes on stock)
  ELF file (stock: 212792 bytes, sha256 3426d140...)
    [0x00000 .. 0x01000)          : ELF header + program headers + pad
    [0x01000 .. 0x33000)          : UEFI firmware volume (FVMAIN_COMPACT), 0x32000 bytes
    [0x33000 .. 0x33F38)          : Qualcomm ELF hash/signature segment (PH2)
  FV (0x32000 bytes)
    [0x000 .. 0x048)              : FV header (signature _FVH, checksum @0x32)
    [0x048 .. 0x26740)            : one FFS file, type 0x0B (FV_IMAGE)
    [0x26740 .. 0x32000)          : 0xFF erased space
  FFS file (24-byte header, data @+0x18)
    data = one GUIDed section (3-byte size + type 0x02 + GUID
           ee4e5898-3914-4259-9d6e-dc7bd79403cf + dataoffset 0x18 + attrs 1)
           payload = raw LZMA1 (".lzma" header: props 0x5d, dict 16 MiB, usize)
  decompressed UEFI image (528584 bytes)
    [0x000 .. 0x008)              : opaque 8-byte prefix (04 00 00 19 c4 10 08 17)
    [0x008 .. 0x810C8)            : inner FV (528576 bytes), ext header @0x60 (offset 0x60)
                                     FFS PAD @0x48, FFS APP @0x78, PE32 section
                                     @0xAC dataoffset 0xB0 -> MZ at payload 0xB8
    ARM64 PE32+ image (0x81000 bytes at payload offset 0xB8)

Checksums (empirically verified against the same reviewed images):
  * FV header: 16-bit sum of the whole header region (HeaderLength bytes) with
    the checksum field zeroed is the two's complement of the stored value;
    i.e. sum16(header with stored checksum) == 0 mod 0x10000.
  * FFS header: Header checksum = (0x100 - sum(bytes[0:23] with bytes 16 and 17
    zeroed)) & 0xFF. File checksum byte = 0xAA ("not computed"). State byte is
    0xF8 in every file of this image and is preserved verbatim.
  * LZMA is not reproducible byte-identically with the system liblzma encoder
    (different encoder implementation); for an unmodified round-trip we copy the
    original LZMA bytes through, and only recompress (liblzma) when payload is
    actually patched.

The Qualcomm PH2 hash segment (0xF38 bytes):
    [0x000 .. 0x1B0)  signed hash table: header + SHA-384 hashes of segments
                      (0x120 = SHA-384 of ELF[0:0x94] i.e. PH0 segment,
                       0x150 = SHA-384 of PH1 (the 0x32000-byte FV),
                       0x180 = 48 zero bytes)
    [0x1B0 .. 0x217)  ECDSA P-384 DER signature over bytes [0:0x1B0)
                      (verified OK with the leaf cert below)
    [0x218 .. 0xA71)  X.509 chain: leaf / intermediate / root
                      ("SECTOOLS SECP384R1 CURVE TEST ROOT", General Use Test Key)
    rest             0xFF padding
We can recompute the SHA-384 digest, but not the signature (no private key).
"""

import hashlib
import json
import lzma
import os
import struct

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

ELF_MAGIC = b"\x7fELF"
MZ = b"MZ"
PARTITION_SIZE = 0x100000

FV_SIGNATURE = b"_FVH"
FV_HEADER_BASE = 0x38          # fixed part before block map

# on-disk (little-endian GUID fields) bytes of ee4e5898-3914-4259-9d6e-dc7bd79403cf
LZMA_SECTION_GUID = bytes.fromhex("98584eee14395942" + "9d6edc7bd79403cf")
LZMA_SECTION_GUID_STR = "ee4e5898-3914-4259-9d6e-dc7bd79403cf"

FFS_TYPE_FV_IMAGE = 0x0B
FFS_TYPE_PAD = 0xF0
SECTION_TYPE_GUID_DEFINED = 0x02
SECTION_TYPE_PE32 = 0x10
SECTION_TYPE_USER_INTERFACE = 0x15

# known SHA-256 values used for validation (decompressed 528584-byte UEFI image)
KNOWN_DECOMPRESSED = {
    "19e7e3c2f9ff464a3896d0747cc188d5b82171c8e8e171e12adf289d558a1f70":
        "stock 10.00.16.13 abl.elf  (== locked_a.c7e1b5 read-back decompressed)",
    "0d05e86323a7dc8e9693d38c21da5346412ff1b38182400fe3b93fdf95d5cd68":
        "author abl-factory.img (658af7...)",
    "c694b35306239ac905fabefed890a570dcba6ee3781b2751815390602ac86364":
        "locked_b (e5821d... dump; different build from locked_a)",
}

# known 1 MiB partition SHA-256
KNOWN_PARTITIONS = {
    "c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469":
        "stock 1 MiB (== firmware-update/abl.elf + 0x00 pad; locked_a dump)",
    "658af73f3319af4c07c733fe6ad184f68c299b678819815bbdacbaaff3b12466":
        "author abl-factory.img (1 MiB, different (factory) build)",
    "e5821df593cbb1687fd66634f411157ee0628e6507e9757f12703feab7d3abf8":
        "locked_b 1 MiB dump",
}

LZMA_FILTERS = [{
    "id": lzma.FILTER_LZMA1,
    "dict_size": 1 << 24,   # 16 MiB, matches original header
    "lc": 3, "lp": 0, "pb": 2,
    "mode": lzma.MODE_NORMAL,
    "nice_len": 32,
    "mf": lzma.MF_BT4,
    "depth": 0,
}]

LZMA_PROPS_BYTE = 0x5D      # (pb*5+lp)*9+lc = (2*5+0)*9+3
LZMA_DICT_SIZE = 1 << 24


class AblError(Exception):
    pass


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def sha256(data):
    return hashlib.sha256(data).hexdigest()


def sha384(data):
    return hashlib.sha384(data).digest()


def align_up(value, alignment):
    return (value + alignment - 1) & ~(alignment - 1)


def u16(b, off=0):
    return struct.unpack_from("<H", b, off)[0]


def u32(b, off=0):
    return struct.unpack_from("<I", b, off)[0]


def u64(b, off=0):
    return struct.unpack_from("<Q", b, off)[0]


def hexoff(value):
    return "0x%x" % value


def guid_on_disk(guid_bytes):
    """Render a UEFI on-disk GUID (mixed endian) as canonical text."""
    return "%08x-%04x-%04x-%s-%s" % (
        struct.unpack_from("<I", guid_bytes, 0)[0],
        struct.unpack_from("<H", guid_bytes, 4)[0],
        struct.unpack_from("<H", guid_bytes, 6)[0],
        guid_bytes[8:10].hex(),
        guid_bytes[10:16].hex(),
    )


def fv_checksum(header):
    """Return the checksum value that must be stored in a FV header.

    `header` is the FV header region (HeaderLength bytes); the checksum field
    itself (offset 0x32) is ignored/zeroed here.
    """
    h = bytearray(header)
    h[0x32] = 0
    h[0x33] = 0
    total = 0
    for i in range(0, len(h) - 1, 2):
        total += h[i] | (h[i + 1] << 8)
    if len(h) & 1:
        total += h[-1]
    return (0x10000 - (total & 0xFFFF)) & 0xFFFF


def fv_checksum_verify(fv):
    hlen = u16(fv, 0x30)
    stored = u16(fv, 0x32)
    h = bytearray(fv[:hlen])
    h[0x32] = 0
    h[0x33] = 0
    total = 0
    for i in range(0, len(h) - 1, 2):
        total += h[i] | (h[i + 1] << 8)
    return ((total + stored) & 0xFFFF) == 0


def ffs_header_checksum(header24):
    """Compute the FFS header checksum byte (0x100 - sum(bytes[0:23], cs=0))."""
    if len(header24) < 24:
        raise AblError("short FFS header")
    h = bytearray(header24)
    h[16] = 0
    h[17] = 0
    return (0x100 - (sum(h[:23]) & 0xFF)) & 0xFF


# ---------------------------------------------------------------------------
# ELF
# ---------------------------------------------------------------------------

def parse_elf(b):
    if len(b) < 52 or b[:4] != ELF_MAGIC:
        raise AblError("not an ELF file")
    (e_type, e_machine, e_version, e_entry, e_phoff, e_shoff, e_flags,
     e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum,
     e_shstrndx) = struct.unpack_from("<HHIIIIIHHHHHH", b, 16)
    info = {
        "e_type": e_type,
        "e_machine": e_machine,
        "e_machine_name": {40: "ARM", 183: "AArch64"}.get(e_machine, hex(e_machine)),
        "e_entry": e_entry,
        "e_flags": e_flags,
        "e_phoff": e_phoff,
        "e_phentsize": e_phentsize,
        "e_phnum": e_phnum,
        "e_ehsize": e_ehsize,
        "file_len": len(b),
        "phdrs": [],
    }
    if e_phentsize != 32:
        raise AblError("unexpected e_phentsize %d" % e_phentsize)
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        (p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz,
         p_flags, p_align) = struct.unpack_from("<IIIIIIII", b, off)
        info["phdrs"].append({
            "index": i,
            "p_type": p_type,
            "p_offset": p_offset,
            "p_vaddr": p_vaddr,
            "p_paddr": p_paddr,
            "p_filesz": p_filesz,
            "p_memsz": p_memsz,
            "p_flags": p_flags,
            "p_align": p_align,
        })
    return info


def find_phdrs(elf_info):
    """Classify program headers: code (PH1) and Qualcomm auth segment (PH2)."""
    code = next((p for p in elf_info["phdrs"] if p["p_type"] == 1 and p["p_filesz"] > 0x1000), None)
    auth = next((p for p in elf_info["phdrs"]
                 if p is not code and p["p_filesz"] > 0 and p["p_offset"] >= 0x1000
                 and p["p_type"] == 0), None)
    if code is None:
        raise AblError("no PT_LOAD code segment found")
    return code, auth


# ---------------------------------------------------------------------------
# FV / FFS / sections
# ---------------------------------------------------------------------------

def parse_fv_header(fv, where="fv"):
    if len(fv) < 0x48 or fv[0x28:0x2C] != FV_SIGNATURE:
        raise AblError("%s: _FVH signature not found at +0x28" % where)
    hlen = u16(fv, 0x30)
    fvlen = u64(fv, 0x20)
    attrs = u32(fv, 0x2C)
    cksum = u16(fv, 0x32)
    ext_off = u16(fv, 0x34)
    revision = fv[0x37]
    # block map
    blocks = []
    off = 0x38
    while off + 8 <= hlen:
        num = u32(fv, off)
        length = u32(fv, off + 4)
        if num == 0 and length == 0:
            break
        blocks.append({"num_blocks": num, "block_length": length})
        off += 8
    info = {
        "offset_in_parent": None,
        "fv_length": fvlen,
        "header_length": hlen,
        "attributes": attrs,
        "checksum": cksum,
        "checksum_valid": fv_checksum_verify(fv),
        "ext_header_offset": ext_off,
        "revision": revision,
        "block_map": blocks,
        "fs_guid": fv[0x10:0x20].hex(),
        "fs_guid_text": guid_on_disk(fv[0x10:0x20]),
        "files": [],
        "free_space": None,
    }
    if ext_off:
        if ext_off + 20 > hlen and ext_off + 20 <= len(fv):
            info["ext_header"] = {
                "offset": ext_off,
                "name_guid": guid_on_disk(fv[ext_off:ext_off + 16]),
                "ext_header_size": u32(fv, ext_off + 16),
            }
        else:
            info["ext_header"] = {"offset": ext_off, "note": "outside this FV"}
    return info


def parse_sections(data, base_label=""):
    """Parse an EFI section list at `data` start. Returns list of dicts."""
    out = []
    off = 0
    while off + 4 <= len(data):
        s3 = data[off:off + 3]
        sec_type = data[off + 3]
        size = s3[0] | (s3[1] << 8) | (s3[2] << 16)
        if size == 0:
            break
        if off + size > len(data):
            raise AblError("%s: section at +0x%x size 0x%x overruns data"
                           % (base_label, off, size))
        sec = {"offset": off, "size": size, "type": sec_type}
        body = data[off + 4:off + size]
        if sec_type == SECTION_TYPE_GUID_DEFINED:
            sec["guid"] = body[0:16].hex()
            sec["guid_text"] = guid_on_disk(body[0:16])
            sec["data_offset"] = u16(body, 16)
            sec["attributes"] = u16(body, 18)
            # DataOffset is measured from the start of the section (it is the
            # size of the common+guided header: 4 + 16 + 2 + 2 = 0x18).
            sec["header_size"] = sec["data_offset"]
            sec["payload_offset"] = sec["offset"] + sec["data_offset"]
            sec["payload_size"] = size - sec["data_offset"]
        elif sec_type == SECTION_TYPE_PE32:
            sec["pe_data_offset"] = sec["offset"] + 4
        elif sec_type == SECTION_TYPE_USER_INTERFACE:
            sec["ui_name"] = body.decode("utf-16-le", "replace").rstrip("\x00")
        out.append(sec)
        off = align_up(off + size, 4)
    return out


def parse_ffs_files(fv, fv_info, start=None):
    files = []
    off = fv_info["header_length"] if start is None else start
    fvlen = fv_info["fv_length"]
    while off + 24 <= fvlen:
        hdr = fv[off:off + 24]
        if hdr == b"\xFF" * 24:
            fv_info["free_space"] = {"offset": off, "size": fvlen - off}
            break
        size = hdr[20] | (hdr[21] << 8) | (hdr[22] << 16)
        if size == 0 or off + size > fvlen:
            fv_info["free_space"] = {"offset": off, "size": fvlen - off,
                                     "note": "invalid next header -> treated as free/erased"}
            break
        stored_hc = hdr[16]
        calc_hc = ffs_header_checksum(hdr)
        file_info = {
            "offset": off,
            "header_size": 24,
            "name_guid": guid_on_disk(hdr[0:16]),
            "header_checksum": stored_hc,
            "header_checksum_calc": calc_hc,
            "header_checksum_valid": stored_hc == calc_hc,
            "file_checksum": hdr[17],
            "type": hdr[18],
            "attributes": hdr[19],
            "size": size,
            "state": hdr[23],
            "data_offset": off + 24,
            "data_size": size - 24,
        }
        data = fv[off + 24:off + size]
        file_info["data_sha256"] = sha256(data)
        try:
            file_info["sections"] = parse_sections(data, "ffs@0x%x" % off)
        except AblError as exc:
            file_info["sections"] = []
            file_info["section_error"] = str(exc)
        files.append(file_info)
        off = align_up(off + size, 8)
    fv_info["files"] = files
    return files


# ---------------------------------------------------------------------------
# PE
# ---------------------------------------------------------------------------

def parse_pe(data, label="pe"):
    if data[:2] != MZ:
        raise AblError("%s: no MZ" % label)
    e_lfanew = u32(data, 0x3C)
    if data[e_lfanew:e_lfanew + 4] != b"PE\x00\x00":
        raise AblError("%s: no PE signature at e_lfanew" % label)
    coff = e_lfanew + 4
    machine, nsec, timestamp, psym, nsym, opt_size, chars = struct.unpack_from(
        "<HHIIIHH", data, coff)
    opt = coff + 20
    magic = u16(data, opt)
    info = {
        "offset": None,
        "e_lfanew": e_lfanew,
        "machine": machine,
        "machine_name": {0xAA64: "ARM64"}.get(machine, hex(machine)),
        "num_sections": nsec,
        "timestamp": timestamp,
        "characteristics": chars,
        "opt_magic": magic,
        "sections": [],
    }
    if magic == 0x10B:      # PE32
        (entry, base_code, image_base, sect_align, file_align) = struct.unpack_from(
            "<IIII", data, opt + 16)[0], u32(data, opt + 20), u32(data, opt + 28), u32(data, opt + 32), u32(data, opt + 36)
        info["image_base"] = image_base
        info["section_alignment"] = u32(data, opt + 32)
        info["file_alignment"] = u32(data, opt + 36)
        info["size_of_image"] = u32(data, opt + 56)
        info["checksum"] = u32(data, opt + 64)
        ndir_off = opt + 92
    elif magic == 0x20B:    # PE32+
        info["image_base"] = u64(data, opt + 24)
        info["section_alignment"] = u32(data, opt + 32)
        info["file_alignment"] = u32(data, opt + 36)
        info["size_of_image"] = u32(data, opt + 56)
        info["checksum"] = u32(data, opt + 64)
        info["entry_point"] = u32(data, opt + 16)
        ndir_off = opt + 108
    else:
        raise AblError("%s: unsupported optional header magic %#x" % (label, magic))
    ndirs = u32(data, ndir_off) if ndir_off + 4 <= len(data) else 0
    names = ["export", "import", "resource", "exception", "security", "reloc",
             "debug", "arch", "globalptr", "tls", "loadcfg", "bound", "iat",
             "delay", "clr", "reserved"]
    dirs = {}
    for i in range(min(ndirs, 16)):
        rva = u32(data, ndir_off + 4 + i * 8)
        size = u32(data, ndir_off + 4 + i * 8 + 4)
        if rva or size:
            dirs["%d_%s" % (i, names[i])] = {"rva": rva, "size": size}
    info["data_directories"] = dirs
    info["certificate_table"] = dirs.get("4_security", {"rva": 0, "size": 0})
    sec_off = opt + opt_size
    for i in range(nsec):
        s = sec_off + i * 40
        if s + 40 > len(data):
            raise AblError("%s: section table overruns" % label)
        name = data[s:s + 8].rstrip(b"\x00").decode("ascii", "replace")
        vsize, va, rsize, raddr = struct.unpack_from("<IIII", data, s + 8)
        flags = u32(data, s + 36)
        info["sections"].append({
            "name": name,
            "virtual_size": vsize,
            "virtual_address": va,
            "raw_size": rsize,
            "raw_offset": raddr,
            "characteristics": flags,
        })
    return info


def pe_rva_to_offset(image_bytes, pe_info, rva):
    """Map a PE RVA to the offset inside the buffer holding the PE."""
    pe_off = pe_info["offset"]
    for sec in pe_info["sections"]:
        if sec["virtual_address"] <= rva < sec["virtual_address"] + max(sec["virtual_size"], sec["raw_size"]):
            delta = rva - sec["virtual_address"]
            if delta >= sec["raw_size"]:
                raise AblError("RVA 0x%x falls in uninitialised section %s" % (rva, sec["name"]))
            return pe_off + sec["raw_offset"] + delta
    raise AblError("RVA 0x%x not mapped by any section" % rva)


# ---------------------------------------------------------------------------
# LZMA
# ---------------------------------------------------------------------------

def lzma_compress(payload):
    """Compress payload as a raw LZMA1 .lzma stream with the original header."""
    raw = lzma.compress(payload, format=lzma.FORMAT_ALONE, filters=LZMA_FILTERS)
    # Rebuild the 13-byte .lzma header deterministically:
    # props | dict_size | uncompressed_size
    header = bytes([LZMA_PROPS_BYTE]) + struct.pack("<I", LZMA_DICT_SIZE) \
        + struct.pack("<Q", len(payload))
    return header + raw[13:]


def lzma_decompress(stream):
    try:
        return lzma.decompress(stream, format=lzma.FORMAT_ALONE)
    except lzma.LZMAError as exc:
        raise AblError("LZMA decompression failed: %s" % exc)


def lzma_header_info(stream):
    if len(stream) < 13:
        raise AblError("short LZMA stream")
    raw_props = stream[0]
    props = raw_props
    lc = props % 9
    props //= 9
    lp = props % 5
    pb = props // 5
    return {
        "format": "lzma_alone",
        "props_byte": raw_props,
        "lc": lc, "lp": lp, "pb": pb,
        "dict_size": u32(stream, 1),
        "uncompressed_size": u64(stream, 5),
        "stream_size": len(stream),
    }


# ---------------------------------------------------------------------------
# hash/signature segment (PH2)
# ---------------------------------------------------------------------------

def parse_auth_segment(auth_bytes, seg1_bytes):
    """Locate hash entries / signature / certificates inside the PH2 segment."""
    info = {
        "size": len(auth_bytes),
        "sha256": sha256(auth_bytes),
        "hash_entries": [],
        "signature": None,
        "signed_region_size": None,
        "certificates": [],
    }
    h = sha384(seg1_bytes)
    start = 0
    while True:
        pos = auth_bytes.find(h, start)
        if pos < 0:
            break
        info["hash_entries"].append({
            "offset": pos,
            "size": 48,
            "kind": "sha384",
            "covers": "PH1 (0x32000-byte FV)",
            "value": h.hex(),
        })
        start = pos + 1
    if not info["hash_entries"]:
        return info
    last_hash_end = max(e["offset"] + 48 for e in info["hash_entries"])
    # ECDSA DER signature: SEQ { INTEGER r, INTEGER s }, r/s length 0x30..0x31
    sig_off = None
    for off in range(last_hash_end, len(auth_bytes) - 8):
        if auth_bytes[off] != 0x30:
            continue
        total = _der_total_len(auth_bytes, off)
        if total and auth_bytes[off + 2] == 0x02 and 0x28 <= auth_bytes[off + 3] <= 0x32:
            sig_off = off
            sig_end = off + total
            break
    if sig_off is None:
        return info
    info["signature"] = {
        "offset": sig_off,
        "size": sig_end - sig_off,
        "algorithm": "ECDSA P-384 (ASN.1 DER, SHA-384)",
        "covers": "PH2 bytes [0, 0x%x)" % sig_off,
        "note": "private key not available on host; cannot re-sign",
    }
    info["signed_region_size"] = sig_off
    # X.509 certificate chain (not part of the signed hash table)
    prev_end = sig_end
    off = sig_end
    while off < len(auth_bytes) - 4:
        if auth_bytes[off:off + 2] == b"\x30\x82":
            total = _der_total_len(auth_bytes, off)
            if total and off >= prev_end:
                seq = auth_bytes[off:off + total]
                info["certificates"].append({
                    "offset": off,
                    "size": total,
                    "sha256": sha256(seq),
                })
                prev_end = off + total
                off = prev_end
                continue
        off += 1
    return info


def _der_total_len(b, off):
    if off + 2 > len(b) or b[off] != 0x30:
        return None
    l = b[off + 1]
    if l < 0x80:
        return 2 + l
    n = l & 0x7F
    if n == 0 or n > 4 or off + 2 + n > len(b):
        return None
    length = int.from_bytes(b[off + 2:off + 2 + n], "big")
    total = 2 + n + length
    if total <= 0 or off + total > len(b):
        return None
    return total


def update_auth_hash(template_ph2, old_ph1, new_ph1):
    """Replace SHA-384(PH1) hash entries in PH2. Returns (new_ph2, entries, changed)."""
    old = sha384(old_ph1)
    new = sha384(new_ph1)
    buf = bytearray(template_ph2)
    positions = []
    start = 0
    while True:
        pos = bytes(buf).find(old, start)
        if pos < 0:
            break
        buf[pos:pos + 48] = new
        positions.append(pos)
        start = pos + 1
    return bytes(buf), positions, bool(positions)


# ---------------------------------------------------------------------------
# full image parse
# ---------------------------------------------------------------------------

def detect_kind(image_bytes):
    if image_bytes[:4] == ELF_MAGIC:
        return "elf"
    if len(image_bytes) == PARTITION_SIZE and image_bytes[:4] == ELF_MAGIC:
        return "partition"
    if len(image_bytes) == PARTITION_SIZE and image_bytes[0x1000:0x1004] == MZ:
        raise AblError("unsupported image layout (MZ at 0x1000)")
    raise AblError("unrecognised image: neither ELF nor 1 MiB ELF-partition dump")


def parse_image(image_bytes):
    """Parse an ELF or 1 MiB partition image into a JSON-able structure."""
    if image_bytes[:4] != ELF_MAGIC:
        raise AblError("not an ELF-based ABL image")
    elf_info = parse_elf(image_bytes)
    code, auth = find_phdrs(elf_info)
    result = {
        "input": {
            "size": len(image_bytes),
            "sha256": sha256(image_bytes),
            "kind": "partition_1mib" if len(image_bytes) == PARTITION_SIZE else "elf",
        },
        "elf": elf_info,
        "layout": {},
        "fv": None,
        "lzma": None,
        "payload": None,
        "inner_fv": None,
        "pe": None,
        "auth": None,
        "warnings": [],
    }
    if len(image_bytes) == PARTITION_SIZE:
        elf_len = _find_elf_extent(image_bytes)
        result["input"]["elf_file_size"] = elf_len
        result["input"]["partition_tail"] = {
            "offset": elf_len,
            "size": PARTITION_SIZE - elf_len,
            "all_zero": all(b == 0 for b in image_bytes[elf_len:]),
        }
    # --- FV ---
    fv_off = code["p_offset"]
    fv_len = code["p_filesz"]
    fv = image_bytes[fv_off:fv_off + fv_len]
    result["layout"]["fv"] = {"offset": fv_off, "size": fv_len}
    fv_info = parse_fv_header(fv, "fv@0x%x" % fv_off)
    fv_info["offset_in_elf"] = fv_off
    parse_ffs_files(fv, fv_info)
    result["fv"] = fv_info
    # --- locate GUIDed LZMA section ---
    lz_sec = None
    for f in fv_info["files"]:
        for s in f.get("sections", []):
            if s["type"] == SECTION_TYPE_GUID_DEFINED and s["guid"] == LZMA_SECTION_GUID.hex():
                lz_sec = (f, s)
                break
        if lz_sec:
            break
    if not lz_sec:
        raise AblError("no LZMA GUIDed section found in FV")
    ffs_file, section = lz_sec
    sec_abs = fv_off + ffs_file["data_offset"] + section["offset"]
    payload_abs = sec_abs + section["data_offset"]
    stream = image_bytes[payload_abs:payload_abs + section["payload_size"]]
    result["layout"]["ffs"] = {"offset": fv_off + ffs_file["offset"],
                               "size": ffs_file["size"]}
    result["layout"]["guid_section"] = {"offset": sec_abs, "size": section["size"]}
    result["layout"]["lzma"] = {"offset": payload_abs, "size": len(stream)}
    result["lzma"] = lzma_header_info(stream)
    payload = lzma_decompress(stream)
    result["layout"]["payload"] = {"offset": None, "size": len(payload),
                                   "note": "decompressed UEFI image (not contiguous in file)"}
    result["payload"] = {
        "size": len(payload),
        "sha256": sha256(payload),
        "known": KNOWN_DECOMPRESSED.get(sha256(payload)),
    }
    # --- inner FV inside payload ---
    sigpos = payload.find(FV_SIGNATURE)
    if sigpos < 0x28:
        raise AblError("no inner FV _FVH in decompressed payload")
    inner_start = sigpos - 0x28
    inner_fv_info = parse_fv_header(payload[inner_start:], "inner-fv")
    inner_len = inner_fv_info["fv_length"]
    inner_fv = payload[inner_start:inner_start + inner_len]
    if inner_start + inner_len > len(payload):
        raise AblError("inner FV overruns decompressed payload")
    if inner_start + inner_len != len(payload):
        result["warnings"].append(
            "decompressed payload has %d trailing byte(s) after inner FV"
            % (len(payload) - inner_start - inner_len))
    parse_ffs_files(inner_fv, inner_fv_info)
    inner_fv_info["offset_in_payload"] = inner_start
    result["inner_fv"] = inner_fv_info
    prefix = payload[:inner_start]
    result["inner_prefix"] = {"size": inner_start, "hex": prefix.hex(),
                              "note": "opaque prefix preserved verbatim"}
    # --- PE inside inner FV ---
    pe_off = None
    pe_size = None
    for f in inner_fv_info["files"]:
        for s in f.get("sections", []):
            if s["type"] == SECTION_TYPE_PE32:
                pe_off = inner_start + f["data_offset"] + s["pe_data_offset"]
                pe_size = s["size"] - 4
                break
        if pe_off is not None:
            break
    if pe_off is None:
        raise AblError("no PE32 section inside inner FV")
    pe_bytes = payload[pe_off:pe_off + pe_size]
    pe_info = parse_pe(pe_bytes, "inner-pe")
    pe_info["offset"] = pe_off
    pe_info["size"] = pe_size
    pe_info["sha256"] = sha256(pe_bytes)
    pe_info["authenticode"] = pe_info.get("certificate_table")
    result["pe"] = pe_info
    result["layout"]["pe"] = {"offset": pe_off, "size": pe_size}
    # --- PH2 hash/signature segment ---
    if auth is not None:
        auth_bytes = image_bytes[auth["p_offset"]:auth["p_offset"] + auth["p_filesz"]]
        seg1 = image_bytes[code["p_offset"]:code["p_offset"] + code["p_filesz"]]
        auth_info = parse_auth_segment(auth_bytes, seg1)
        auth_info["offset_in_elf"] = auth["p_offset"]
        auth_info["program_header"] = auth
        # PH0-segment hash (covers ELF header + program headers)
        ph0 = next((p for p in elf_info["phdrs"] if p["p_filesz"] and p["p_offset"] == 0), None)
        if ph0 is not None:
            h0 = sha384(image_bytes[0:ph0["p_filesz"]])
            pos = auth_bytes.find(h0)
            if pos >= 0:
                auth_info.setdefault("other_hash_entries", []).append({
                    "offset": pos, "size": 48, "kind": "sha384",
                    "covers": "PH0 segment (ELF header + phdrs, %d bytes)" % ph0["p_filesz"],
                })
        result["warnings"].append(
            "PH2 is a signed Qualcomm hash segment: patching PH1 requires "
            "recomputing a SHA-384 entry, but the ECDSA P-384 signature cannot "
            "be reproduced offline (no private key). Whether XBL enforces it is "
            "not determinable host-side.")
        result["layout"]["auth"] = {"offset": auth["p_offset"], "size": auth["p_filesz"]}
        result["auth"] = auth_info
    else:
        result["warnings"].append("no PH2 auth segment found")
    return result


def _find_elf_extent(image_bytes):
    """For a 1 MiB partition dump, find the logical end of the ELF file.

    The ELF file size is not stored in the ELF header; on this platform it is
    0x33000 + PH2.filesz (i.e. the end of the last program header segment).
    """
    elf_info = parse_elf(image_bytes)
    code, auth = find_phdrs(elf_info)
    end = code["p_offset"] + code["p_filesz"]
    if auth is not None:
        end = max(end, auth["p_offset"] + auth["p_filesz"])
    return end


# ---------------------------------------------------------------------------
# rebuild
# ---------------------------------------------------------------------------

def compress_payload(template_payload, payload, force_recompress=False):
    """Return (lzma_stream, mode, note). Copy-through guarantees bit-identical
    round-trip when payload was not modified."""
    if not force_recompress and payload == template_payload:
        return None, "copy-through", (
            "payload identical to template -> original LZMA bytes reused "
            "(byte-identical round-trip)")
    return lzma_compress(payload), "liblzma-recompress", (
        "payload changed -> recompressed with system liblzma; stream is valid "
        "but not byte-identical to the vendor encoder")


def rebuild_image(template_bytes, payload, auth_mode="update",
                  force_recompress=False, out_partition=True):
    """Rebuild an ELF (or 1 MiB partition) image around a decompressed payload.

    auth_mode: "update" -> recompute SHA-384(PH1) hash entries in PH2
               "keep"   -> copy PH2 from template verbatim
    Returns (image_bytes, meta_dict).
    """
    t = parse_image(template_bytes)
    if t["payload"] is None:
        raise AblError("template parse failed")
    template_payload = _decompress_payload_from_image(t, template_bytes)
    code = next(p for p in t["elf"]["phdrs"] if p["p_type"] == 1 and p["p_filesz"] > 0x1000)
    fv_off = code["p_offset"]
    fv_len = code["p_filesz"]
    ffs_off = t["layout"]["ffs"]["offset"] - fv_off
    sec_off = t["layout"]["guid_section"]["offset"] - fv_off
    stream, mode, note = compress_payload(template_payload, payload, force_recompress)
    if stream is None:
        # reuse original section bytes
        lz_off = t["layout"]["lzma"]["offset"] - fv_off
        stream = template_bytes[fv_off + lz_off:fv_off + lz_off + t["layout"]["lzma"]["size"]]
    # --- section ---
    tpl_section = None
    for f in t["fv"]["files"]:
        for s in f.get("sections", []):
            if s["type"] == SECTION_TYPE_GUID_DEFINED and s["guid"] == LZMA_SECTION_GUID.hex():
                tpl_section = s
                break
    if tpl_section is None:
        raise AblError("template LZMA section gone")
    data_offset = tpl_section["data_offset"]   # includes the 4-byte common header
    section = bytearray()
    sec_size = data_offset + len(stream)
    if sec_size > 0xFFFFFF:
        raise AblError("section too large")
    section += sec_size.to_bytes(3, "little") + bytes([SECTION_TYPE_GUID_DEFINED])
    section += bytes.fromhex(tpl_section["guid"])
    section += struct.pack("<HH", data_offset, tpl_section["attributes"])
    section += stream
    # --- FFS header ---
    tpl_file = next(f for f in t["fv"]["files"] if f["type"] == FFS_TYPE_FV_IMAGE)
    file_size = 24 + len(section)
    ffs_off = tpl_file["offset"]
    hdr = bytearray(template_bytes[fv_off + ffs_off:fv_off + ffs_off + 24])
    hdr[16] = 0
    hdr[17] = 0
    hdr[20:23] = file_size.to_bytes(3, "little")
    hdr[16] = ffs_header_checksum(hdr)
    hdr[17] = 0xAA
    if file_size > fv_len - ffs_off:
        raise AblError("compressed image does not fit FV: file 0x%x > space 0x%x"
                       % (file_size, fv_len - ffs_off))
    # --- FV ---
    new_fv = bytearray(fv_len)
    new_fv[:0x48] = template_bytes[fv_off:fv_off + 0x48]
    new_fv[ffs_off:ffs_off + 24] = hdr
    new_fv[ffs_off + 24:ffs_off + 24 + len(section)] = section
    for i in range(ffs_off + 24 + len(section), fv_len):
        new_fv[i] = 0xFF
    fv_cks = fv_checksum(new_fv[:u16(new_fv, 0x30)])
    new_fv[0x32] = fv_cks & 0xFF
    new_fv[0x33] = (fv_cks >> 8) & 0xFF
    # --- ELF ---
    new_elf = bytearray(template_bytes[:fv_off]) + new_fv + bytearray(template_bytes[fv_off + fv_len:])
    # --- PH2 auth hash update ---
    auth_meta = {"mode": auth_mode}
    if t["auth"] is not None:
        auth = next(p for p in t["elf"]["phdrs"]
                    if p is not code and p["p_filesz"] > 0 and p["p_offset"] >= 0x1000
                    and p["p_type"] == 0)
        ph2_off = auth["p_offset"]
        ph2_len = auth["p_filesz"]
        old_ph1 = template_bytes[fv_off:fv_off + fv_len]
        new_ph1 = bytes(new_elf[fv_off:fv_off + fv_len])
        if auth_mode == "update":
            new_ph2, positions, changed = update_auth_hash(new_elf[ph2_off:ph2_off + ph2_len],
                                                           old_ph1, new_ph1)
            new_elf[ph2_off:ph2_off + ph2_len] = new_ph2
            auth_meta.update({
                "hash_updated": changed,
                "hash_entries_updated": positions,
                "old_sha384_ph1": sha384(old_ph1).hex(),
                "new_sha384_ph1": sha384(new_ph1).hex(),
                "signature_valid": False,
                "signature_note": ("ECDSA P-384 signature at PH2+0x1B0 now covers a "
                                   "modified hash table -> invalid; cannot be re-signed "
                                   "offline. If XBL enforces the signature the image will "
                                   "be rejected."),
            })
        else:
            auth_meta.update({
                "hash_updated": False,
                "signature_note": "PH2 copied from template verbatim; PH1 digest no "
                                  "longer matches the stored SHA-384.",
            })
    # --- partition padding ---
    elf_len = len(new_elf)
    if out_partition:
        if len(template_bytes) == PARTITION_SIZE:
            out = new_elf + template_bytes[elf_len:] if len(template_bytes) > elf_len else new_elf
        else:
            out = new_elf + bytes(PARTITION_SIZE - elf_len)
        if len(out) != PARTITION_SIZE:
            raise AblError("partition rebuild length mismatch: %d" % len(out))
    else:
        out = new_elf
    meta = {
        "auth": auth_meta,
        "compression": {"mode": mode, "note": note,
                        "lzma_stream_size": len(stream),
                        "template_lzma_stream_size": t["layout"]["lzma"]["size"],
                        "delta": len(stream) - t["layout"]["lzma"]["size"]},
        "offsets": {
            "fv": fv_off, "ffs": ffs_off, "section": sec_off,
            "lzma": t["layout"]["lzma"]["offset"], "pe": t["layout"]["pe"]["offset"],
        },
        "sizes": {
            "fv": fv_len, "ffs_file": file_size, "guid_section": len(section),
            "lzma": len(stream), "payload": len(payload), "elf": elf_len,
        },
        "checksums": {
            "fv_header_checksum": fv_cks,
            "ffs_header_checksum": hdr[16],
            "ffs_file_checksum_byte": hdr[17],
            "ffs_state_byte": hdr[23],
            "fv_checksum_verify_after_build": None,
        },
        "payload": {"size": len(payload), "sha256": sha256(payload)},
        "output": {"size": len(out), "sha256": sha256(out)},
    }
    # sanity: re-parse output
    reparsed = parse_image(out)
    meta["checksums"]["fv_checksum_verify_after_build"] = reparsed["fv"]["checksum_valid"]
    meta["checksums"]["ffs_header_checksum_valid_after_build"] = (
        reparsed["fv"]["files"][0]["header_checksum_valid"])
    meta["payload_roundtrip_ok"] = reparsed["payload"]["sha256"] == sha256(payload)
    return out, meta


def _decompress_payload_from_image(parsed, image_bytes):
    lz = parsed["layout"]["lzma"]
    stream = image_bytes[lz["offset"]:lz["offset"] + lz["size"]]
    return lzma_decompress(stream)


# ---------------------------------------------------------------------------
# misc
# ---------------------------------------------------------------------------

def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)
