#!/usr/bin/env python3
"""Apply candidate patches to the decompressed ABL UEFI image and rebuild an image.

Patch specification (JSON):
{
  "name": "cand_x",
  "description": "...",
  "patches": [
    {"offset": "0x52342", "ascii": " mp_state=engineering", "nul": true,
     "comment": "..."},
    {"offset": "0x5500a", "ascii": " androidboot.secure_debug=1",
     "comment": "..."},
    {"pe_rva": "0x4a5ec", "hex": "1f2003d5",
     "comment": "b.ne -> nop"}
  ]
}

Patches are applied to the *decompressed* UEFI image (528584 bytes). Offsets are
absolute offsets in that image; `pe_rva` is mapped through the PE section table.
`hex`/`ascii` give the replacement bytes; ascii gets an extra NUL when "nul": true.

The rebuilt image gets:
  * FFS header checksum + FV header checksum recomputed (recorded),
  * the PH2 SHA-384(PH1) hash entry updated (--auth update, default),
  * the PH2 ECDSA signature left stale: it CANNOT be regenerated (no private key).
If XBL enforces that signature the patched image will be rejected at boot.

Safety: with no --spec a harmless placeholder patch is applied (last byte of the
inner-FV 0xFF padding) to exercise the whole pipeline without changing code.

This module is offline only.  The preparation session calls
:func:`apply_patches` through ``abl_derive.py``; the command line is kept for
reproducible offline inspection:

  abl_patch.py --template stock-abl.bin --spec specs/cand_c_w22_minimal.json -o candidate.img
  abl_patch.py --template stock-abl.bin --placeholder -o placeholder.img

Every patch may pin ``old_hex`` as well as the replacement ``hex``; a stale
patch is then rejected instead of silently rewriting different bytes.
"""

import argparse
import os
import sys

try:  # package import (the preparation host) or direct script execution
    from . import abl_common as ac
except ImportError:  # pragma: no cover - only when run as a standalone script
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import abl_common as ac

HERE = os.path.dirname(os.path.abspath(__file__))


def parse_int(value):
    if isinstance(value, int):
        return value
    return int(str(value), 0)


def apply_patches(parsed, payload, spec):
    """Return (patched_payload, applied_list)."""
    buf = bytearray(payload)
    applied = []
    for i, patch in enumerate(spec.get("patches", [])):
        if "offset" in patch:
            offset = parse_int(patch["offset"])
            how = "absolute payload offset"
        elif "pe_rva" in patch:
            rva = parse_int(patch["pe_rva"])
            offset = ac.pe_rva_to_offset(payload, parsed["pe"], rva) - parsed["pe"]["offset"]
            offset = parsed["pe"]["offset"] + (offset - 0)  # keep explicit
            how = "PE RVA 0x%x" % rva
        else:
            raise ac.AblError("patch #%d has neither 'offset' nor 'pe_rva'" % i)
        if "hex" in patch:
            repl = bytes.fromhex(patch["hex"])
        elif "ascii" in patch:
            repl = patch["ascii"].encode("latin-1")
            if patch.get("nul"):
                repl += b"\x00"
        else:
            raise ac.AblError("patch #%d has neither 'hex' nor 'ascii'" % i)
        if offset < 0 or offset + len(repl) > len(buf):
            raise ac.AblError("patch #%d out of range (0x%x+0x%x)"
                              % (i, offset, len(repl)))
        original = bytes(buf[offset:offset + len(repl)])
        if original == repl:
            raise ac.AblError("patch #%d makes no change at 0x%x and is likely stale"
                              % (i, offset))
        expected = patch.get("old_hex")
        if expected is not None and original.hex() != str(expected).lower():
            raise ac.AblError("patch #%d expected old bytes %s at 0x%x but found %s"
                              % (i, expected, offset, original.hex()))
        buf[offset:offset + len(repl)] = repl
        applied.append({
            "index": i,
            "offset": offset,
            "size": len(repl),
            "locator": how,
            "old_hex": original.hex(),
            "new_hex": repl.hex(),
            "comment": patch.get("comment", ""),
        })
    return bytes(buf), applied


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--template", required=True,
                    help="reference ELF or 1 MiB image (typically stock abl.elf)")
    ap.add_argument("--spec", help="patch specification JSON")
    ap.add_argument("--placeholder", action="store_true",
                    help="apply the harmless placeholder patch instead of --spec")
    ap.add_argument("-o", "--out", required=True, help="output 1 MiB image")
    ap.add_argument("--out-elf", action="store_true", help="write bare ELF instead")
    ap.add_argument("--auth", choices=["update", "keep"], default="update",
                    help="update PH2 SHA-384(PH1) hash entry (default) or keep PH2")
    ap.add_argument("--meta", help="write build metadata JSON here")
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args(argv)

    if bool(args.spec) == bool(args.placeholder):
        ap.error("give exactly one of --spec or --placeholder")

    with open(args.template, "rb") as fh:
        template = fh.read()
    parsed = ac.parse_image(template)
    payload = ac._decompress_payload_from_image(parsed, template)

    if args.placeholder:
        spec = {
            "name": "placeholder",
            "description": "harmless placeholder: flip last byte of inner-FV 0xFF padding",
            "patches": [{
                "offset": len(payload) - 1,
                "hex": "fe",
                "comment": "last byte of inner FV 0x%x tail padding (0xFF -> 0xFE)"
                           % parsed["inner_fv"]["fv_length"],
            }],
        }
    else:
        spec = ac.read_json(args.spec)

    try:
        patched_payload, applied = apply_patches(parsed, payload, spec)
        out, meta = ac.rebuild_image(template, patched_payload,
                                     auth_mode=args.auth,
                                     out_partition=not args.out_elf)
    except ac.AblError as exc:
        print("[FAIL] %s" % exc, file=sys.stderr)
        return 2

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as fh:
        fh.write(out)

    result = {
        "spec": {"name": spec.get("name"), "description": spec.get("description"),
                 "source": os.path.abspath(args.spec) if args.spec else "built-in placeholder"},
        "patches": applied,
        "template": {"path": os.path.abspath(args.template),
                     "sha256": ac.sha256(template)},
        "output": {"path": os.path.abspath(args.out), "size": len(out),
                   "sha256": ac.sha256(out)},
        "payload": {"original_sha256": ac.sha256(payload),
                    "patched_sha256": ac.sha256(patched_payload),
                    "size": len(patched_payload)},
        "build": meta,
    }

    # verification: re-parse the output and confirm patched bytes landed
    if not args.no_verify:
        reparsed = ac.parse_image(out)
        rp = ac._decompress_payload_from_image(reparsed, out)
        ok = rp == patched_payload
        result["verify"] = {
            "payload_roundtrip_ok": ok,
            "fv_checksum_valid": reparsed["fv"]["checksum_valid"],
            "ffs_header_checksum_valid": reparsed["fv"]["files"][0]["header_checksum_valid"],
            "patched_bytes_present": all(
                rp[p["offset"]:p["offset"] + p["size"]] == bytes.fromhex(p["new_hex"])
                for p in applied),
        }
        if not ok:
            print("[FAIL] verification: rebuilt payload differs from patched payload",
                  file=sys.stderr)
            return 3
    if args.meta:
        ac.write_json(args.meta, result)

    print("patched image : %s" % args.out)
    print("  size        : %d" % len(out))
    print("  sha256      : %s" % ac.sha256(out))
    print("  spec        : %s (%s)" % (spec.get("name"), result["spec"]["source"]))
    for p in applied:
        print("  patch %-2d    : %s 0x%x..0x%x  %s -> %s  %s"
              % (p["index"], p["locator"], p["offset"],
                 p["offset"] + p["size"], p["old_hex"], p["new_hex"], p["comment"]))
    print("  payload     : %d bytes  sha256 %s"
          % (len(patched_payload), ac.sha256(patched_payload)))
    comp = meta["compression"]
    print("  compression : %s (lzma %d bytes, delta %+d vs template)"
          % (comp["mode"], comp["lzma_stream_size"], comp["delta"]))
    c = meta["checksums"]
    print("  checksums   : FV=0x%04x (valid=%s) FFS-hdr=0x%02x (valid=%s) "
          "FFS-file=0x%02x state=0x%02x"
          % (c["fv_header_checksum"], c["fv_checksum_verify_after_build"],
             c["ffs_header_checksum"], c["ffs_header_checksum_valid_after_build"],
             c["ffs_file_checksum_byte"], c["ffs_state_byte"]))
    print("  offsets     : FV=0x%x FFS=0x%x section=0x%x LZMA=0x%x PE(payload)=0x%x"
          % (meta["offsets"]["fv"], meta["offsets"]["ffs"], meta["offsets"]["section"],
             meta["offsets"]["lzma"], meta["offsets"]["pe"]))
    a = meta["auth"]
    print("  auth        : mode=%s hash_updated=%s entries=%s"
          % (a["mode"], a.get("hash_updated"), a.get("hash_entries_updated")))
    print("  signature   : %s" % a.get("signature_note", ""))
    if not args.no_verify:
        v = result["verify"]
        print("  verify      : payload-roundtrip=%s fv-cksum=%s ffs-cksum=%s bytes-present=%s"
              % (v["payload_roundtrip_ok"], v["fv_checksum_valid"],
                 v["ffs_header_checksum_valid"], v["patched_bytes_present"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
