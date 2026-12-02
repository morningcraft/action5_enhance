# Native capability template (SD1 scaffold)

This directory is the starting point for a `a5-capability-sdk/v1` package. It
contains only the public ABI and one deliberately minimal slot; it is not a
general `LD_PRELOAD` hook template.

## Build

```sh
ZIG=/path/to/zig ./build.sh /tmp/a5-example-build
```

The output is an ARM64 shared object exporting:

- `a5_capability_info` — required identity/slot bitmap;
- `a5_slot_photo_geometry` — the slot declared in `capability.json`.

Host tests can compile `src/example_slot.c` with the system C compiler and load
it through `ctypes`; see `tests/test_capability_sdk.py`.

## Rules

- Do not add symbols or slots that are not in `capability.json`.
- Do not write source buffers, files, systemd units, package manifests or user
  media from a slot.
- Return `A5_E*` on failure and keep error strings bounded.
- No blocking on UI/Binder/network/sleep inside a slot.
- The real loader must reject an ABI/profile/slot mismatch and keep the stock
  path working.

## SD1 status

Implemented here: public header, source descriptor, ARM64 build script and
host-side fake harness. SD2 now provides native pack/validate/sign/verify/plan, an isolated loader and
local transport; see [runtime notes](../../NATIVE_RUNTIME.md). Native installation
and Workbench validation remain SD3. Build into a clean output directory; a
compiled library is not yet an installed camera capability.
