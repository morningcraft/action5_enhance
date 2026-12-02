# Bundled Python EDL runtime

These archives are extracted into the macOS Workbench runtime's
`python/lib/python3.12/site-packages` during `workbench/macos/build.sh`.

- `edlclient-3.62-colorama-0.4.6.tar.gz`
  - edlclient 3.62 — https://github.com/bkerler/edl — GPL-3.0
    (`EDLCLIENT-LICENSE-GPL-3.0.txt`; source is the archive itself)
  - colorama 0.4.6 — https://github.com/tartley/colorama — BSD-3-Clause
    (`COLORAMA-LICENSE-BSD-3-Clause.txt`)
- Runtime dependencies already bundled by the portable Python build: PyUSB 1.3.1,
  libusb 1.0.
- Only the `edlclient.Library.Connection.usblib` and `edlclient.Library.sahara`
  imports used by `foundation/prep/edl.py` are exercised by the Workbench; the
  CLI tools in the package are not installed as entry points.
