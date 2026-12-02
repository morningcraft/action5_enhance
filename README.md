**English** | [简体中文](README.zh-CN.md)

# Action 5 Workbench

Cross-platform local maintenance tooling for the **DJI Osmo Action 5 Pro**:
capability packages, photo/video enhancements, device preparation and recovery.

> This is an independent, unofficial project. It is not affiliated with,
> endorsed by, or supported by DJI. Use at your own risk.

## What it is

This repository contains the source for:

| Component | Purpose |
|---|---|
| `workbench/` | Shared responsive web UI + `/api` contract, macOS host and Android app |
| `foundation/` | Camera-side runtime, EDL preparation/restore and package lifecycle |
| `capabilities/` | Capability packages: Foundation, a5CLI, photo-enhance, devtools-ui |
| `knowledge/` | Architecture, safety and pipeline reference notes |
| `examples/` | Small capability package examples |

The same web frontend and contract are used by the macOS and Android hosts.
The macOS build uses Node.js + Python; the Android build uses Kotlin, a WebView
and Android USB Host. Capability packages are installed on the camera and run
as root, so install only packages you trust.

## Supported range

- Camera: DJI Osmo Action 5 Pro, profile `qcs8550_ac204`,
  firmware baseline `ac204-b4deabe-5.15.123-ab602`.
- macOS: Apple Silicon, macOS 13 or newer.
- Android: Android 8.0 (API 26) or newer, with USB Host/OTG.

Other firmware, models or regions are not supported by this snapshot. The
EDL/unlock path is optional and requires a locally supplied Firehose loader and
deep-flash cable; see `BUILDING.md` and `SECURITY.md`.

## Build and test

See [BUILDING.md](BUILDING.md). Quick checks:

```sh
PYTHONPATH=tests python3 -m unittest discover -s tests -p 'test_prep*.py'
node --test tests/workbench_prep_http.test.mjs tests/workbench_prep_process.test.mjs
node workbench/build-web-dist.mjs
node tests/test_contract.mjs
node tests/test_web_dist.mjs
```

## Repository layout

```text
workbench/       UI, contract, macOS/Android host implementations
foundation/      camera-side runtime and preparation/restore logic
capabilities/    capability package sources
knowledge/       architecture, safety, pipelines
examples/        example capability packages
tests/           unit, browser and integration tests
```

## Safety

- Capability packages execute as root on the camera.
- EDL/unlock/recovery can leave the camera unbootable if interrupted.
- Keep stock backups; do not use this on a camera you cannot recover.
- Do not commit vendor firmware, Firehose loaders, ABL images, user data or
  signing private keys.

Read [SECURITY.md](SECURITY.md) and [knowledge/SAFETY.md](knowledge/SAFETY.md)
before installing packages or using EDL.

## License

Project code is licensed under **GPL-3.0-or-later**; documentation and diagrams
are **CC BY-SA 4.0**. See `LICENSE`, `LICENSES/`, `NOTICE.md` and
`THIRD_PARTY.md`.
