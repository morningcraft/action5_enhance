"""Self-contained ABL image primitives vendored into the preparation host.

The two modules here are offline file parsers/rebuilders only: ``abl_common``
models the stock Qualcomm ELF/FV/FFS/LZMA/PE layout and ``abl_patch`` applies a
reviewed instruction patch and rebuilds a 1 MiB partition image.  Nothing in
this package talks to USB, EDL, adb or a device.

``abl_derive.py`` (one directory up) is the only entry point the preparation
session uses; it pins the supported stock digest and verifies the resulting
payload/partition structure.
"""
