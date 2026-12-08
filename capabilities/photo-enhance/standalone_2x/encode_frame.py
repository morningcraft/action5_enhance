#!/usr/bin/env python3
"""Encode an isolated NV12 frame; this process never triggers a camera action."""
import argparse
import ctypes
import json
import os
import sys
import time
from pathlib import Path


FULL_SIZE = (7296, 5472)
ROI_SIZE = (3648, 2736)
LIBRARY_PATH = "/data/local/a5-2x/liba5_2x_camera.so"


def uint64(value):
    try:
        parsed = int(value, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an unsigned 64-bit integer") from error
    if not 0 <= parsed <= (1 << 64) - 1:
        raise argparse.ArgumentTypeError("must be an unsigned 64-bit integer")
    return parsed


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("raw")
    parser.add_argument("jpeg")
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--companions", nargs=4, type=int, metavar=("THUMB_W", "THUMB_H", "SCREEN_W", "SCREEN_H"),
                        default=(160, 120, 960, 720))
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--crop-2x", action="store_true")
    inputs.add_argument("--roi-input", action="store_true",
                        help="raw is an already tightly packed centered 3648x2736 NV12 ROI")
    inputs.add_argument("--processed-input", action="store_true",
                        help="raw is the owned 1x or 2x NV12 frame; dimensions are explicit")
    parser.add_argument("--lut-id",type=int,default=0)
    parser.add_argument("--strength",type=int,choices=range(0,101,10),default=60)
    parser.add_argument("--token", type=uint64)
    parser.add_argument("--status")
    args = parser.parse_args(argv)
    if not 0 <= args.lut_id <= 0xffffffff:parser.error("--lut-id must be a catalog ID")
    if (args.token is None) != (args.status is None):
        parser.error("--token and --status must be used together")
    if args.status is not None and args.status != args.raw + ".encode.status":
        parser.error("--status must be raw + '.encode.status'")
    default_width, default_height = ROI_SIZE if args.roi_input else FULL_SIZE
    args.width = default_width if args.width is None else args.width
    args.height = default_height if args.height is None else args.height
    if args.width <= 0 or args.height <= 0 or args.width % 2 or args.height % 2:
        parser.error("--width and --height must be positive even values")
    return args


def configure(library):
    encoder = library.a5_photo_yuv_encode_file
    encoder.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    encoder.restype = ctypes.c_int
    scaled = library.a5_photo_yuv_encode_scaled_file
    scaled.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int]
    scaled.restype = ctypes.c_int
    return encoder, scaled


def output_paths(jpeg):
    return jpeg, jpeg + ".thumb.jpg", jpeg + ".screen.jpg"


def reject_existing_outputs(paths):
    for file_path in paths:
        # lexists also rejects a dangling symlink: never let the C encoder follow it.
        if os.path.lexists(file_path):
            raise RuntimeError("output already exists; refusing to replace it: " + file_path)


def require_nonempty(paths):
    for file_path in paths:
        if not Path(file_path).is_file() or Path(file_path).stat().st_size == 0:
            raise RuntimeError("encoder did not complete a non-empty output: " + file_path)


def encode(args, library_loader=ctypes.CDLL):
    if os.path.exists("/tmp/a5-photo-yuv.enabled") or os.path.exists("/tmp/a5-photo-yuv.live"):
        raise RuntimeError("another YUV experiment is enabled")
    outputs = output_paths(args.jpeg)
    reject_existing_outputs(outputs)
    library = library_loader(LIBRARY_PATH)
    encoder, scaled = configure(library)
    raw, width, height, crop = args.raw, args.width, args.height, None
    if args.crop_2x:
        crop = args.raw + ".crop2x.nv12"
        cropper = library.a5_nv12_center_2x_file
        cropper.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        cropper.restype = ctypes.c_int
        crop_result = cropper(os.fsencode(raw), os.fsencode(crop), width, height)
        if crop_result:
            raise RuntimeError("center crop failed: " + str(crop_result))
        raw, width, height = crop, width // 2, height // 2
    lut_report=None
    if args.lut_id:
        started=time.monotonic();lut_raw=args.raw+'.lut.nv12';error=None;rc=-1;asset=None
        try:
            from lut_catalog import resolve_asset
            # IDs map to immutable resources, including tombstones admitted
            # before a source-file update or removal.
            asset=resolve_asset(args.lut_id,visible=False,verify=True)
            lutlib=library_loader('/data/local/a5-2x/libphoto_lut.so')
            apply=lutlib.a5_photo_lut_nv12_file
            apply.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint,ctypes.c_uint,
                            ctypes.c_char_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int]
            apply.restype=ctypes.c_int
            path=asset['path']
            rc=apply(os.fsencode(raw),os.fsencode(lut_raw),width,height,os.fsencode(path),args.strength,601,0,8)
            if rc:raise RuntimeError('LUT engine rc='+str(rc))
            raw=lut_raw
        except Exception as exception:
            error=str(exception)
            # Keep the known 1x/2x geometry and JPEG path alive. Only the LUT
            # is suspended until an explicit new style selection clears this.
            Path('/run/a5-2x/photo-lut.error').write_text(error+'\n')
        lut_report={'token':args.token,'lut':args.lut_id,'strength':args.strength,
                    'width':width,'height':height,'matrix':601,'range':'full',
                    'applied':error is None,'rc':rc,'error':error,
                    'asset_name':asset['name'] if asset else None,
                    'asset_sha256':asset['sha256'] if asset else None,
                    'elapsed_ms':round((time.monotonic()-started)*1000,2)}
        Path(args.raw+'.lut.json').write_text(json.dumps(lut_report))
        with Path('/run/a5-2x/photo-lut.log').open('a') as log:log.write(json.dumps(lut_report)+'\n')
    result = encoder(os.fsencode(raw), os.fsencode(args.jpeg), width, height)
    if result:
        raise RuntimeError("main JPEG encoding failed: " + str(result))
    thumb_w, thumb_h, screen_w, screen_h = args.companions
    for suffix, destination_width, destination_height in (
        (".thumb.jpg", thumb_w, thumb_h), (".screen.jpg", screen_w, screen_h)
    ):
        result = scaled(os.fsencode(raw), os.fsencode(args.jpeg + suffix), width, height,
                        destination_width, destination_height)
        if result:
            raise RuntimeError("scaled JPEG encoding failed: " + str(result))
    require_nonempty(outputs)
    return {"result": 0, "width": width, "height": height, "crop_2x": args.crop_2x,
            "roi_input": args.roi_input, "crop_file": crop,"lut":lut_report,
            "jpeg_bytes": Path(args.jpeg).stat().st_size}


def publish_atomic(path, payload):
    """Atomically publish an ASCII sidecar beside the owned raw NV12 input."""
    directory = os.path.dirname(path) or "."
    temporary = os.path.join(directory, "." + os.path.basename(path) + ".tmp." +
                             str(os.getpid()) + "." + os.urandom(8).hex())
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary, flags, 0o600)
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(descriptor, payload[offset:])
        os.fsync(descriptor)
    except BaseException:
        try:
            os.unlink(temporary)
        finally:
            os.close(descriptor)
        raise
    else:
        os.close(descriptor)
        try:
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise


def publish_status(status, token, result):
    """Atomically publish exactly one token/result line beside the raw NV12 input."""
    publish_atomic(status, (str(token) + " " + str(result) + "\n").encode("ascii"))


def publish_lut_proof(args, report):
    """Publish a same-shutter LUT proof only for the verified baked JPEG triplet."""
    lut = report.get("lut") if report else None
    if not (args.token is not None and args.lut_id > 0 and args.strength > 0 and
            isinstance(lut, dict) and lut.get("applied") is True and lut.get("rc") == 0 and
            lut.get("token") == args.token and lut.get("lut") == args.lut_id and
            lut.get("strength") == args.strength):
        return False
    proof = (str(args.token) + " " + str(args.lut_id) + " " + str(args.strength) + "\n")
    publish_atomic(args.raw + ".lut.applied", proof.encode("ascii"))
    return True


def main(argv=None, library_loader=ctypes.CDLL):
    args = parse_args(argv)
    result = 1
    report = None
    try:
        report = encode(args, library_loader)
        result = 0
    except BaseException as error:
        print("encode_frame.py: " + str(error), file=sys.stderr)
    finally:
        if args.status is not None:
            # The return path treats a success status as permission to read the
            # same-shutter proof, so the proof must become visible first. A
            # proof-sidecar I/O failure does not discard an otherwise valid JPEG.
            if result == 0:
                try:
                    publish_lut_proof(args, report)
                except BaseException as error:
                    print("encode_frame.py: could not publish LUT proof: " + str(error), file=sys.stderr)
            try:
                publish_status(args.status, args.token, result)
            except BaseException as error:
                print("encode_frame.py: could not publish status: " + str(error), file=sys.stderr)
                result = 1
    if result == 0:
        print(json.dumps(report))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
