**English** | [简体中文](README.zh-CN.md)

![Action 5 Workbench icon](branding/action5-workbench-icon-192.png)

# Action 5 Workbench

**A workbench that adds capabilities to the DJI Osmo Action 5 Pro.**

No Linux shell, no firmware build. Connect the camera in deep-flash mode to an
Android phone or a Mac, tap through unlock and root, then install capability
packages that add photo-mode LUTs, 2x crop, JPEG+RAW and more. If you want to
build your own feature, the repository includes examples and an SDK path for
AI-assisted development.

> Unofficial project, not affiliated with or endorsed by DJI. Unlocking and
> installing packages carry risk; read [SECURITY.md](SECURITY.md) first.

## The short version

The Action 5 has **no in-camera real-time LUT**: a LUT can only be applied in
Mimo when exporting after shooting.

This project adds **in-camera LUT preview, switching and direct output to Photo
mode**:

1. unlock and root the camera once from a phone;
2. install a capability package called `photo-enhance`;
3. copy your `.cube` into `A5Enhance/LUT/` and reboot the camera;
4. choose a LUT in Photo mode, preview it, switch, and shoot with it applied.

> **What is a capability package?** A small feature pack for the camera. Install
> it to add a feature; uninstall or roll back when you no longer want it.

## What works today

### 1. Unlock and root from a phone

The Android app talks to the camera's 9008 deep-flash mode over USB Host:

- reads the camera's own stock ABL and derives the engineering image on-device;
- no user-supplied ABL file and no computer required;
- verifies every write by reading it back, with rollback on failure;
- keeps stock backups for recovery.

On the test camera, the write completes in a few seconds after 9008 is connected;
switch to a normal USB 3 cable afterwards to verify root.

### 2. LUTs and photo capabilities in Photo mode

Install the `photo-enhance` package to get:

- **Photo-mode LUTs**: in-camera preview, switching and direct output; import a
  `.cube` and adjust strength;
- **2x zoom**: center crop from the CMOS for an equivalent 2x lossless zoom at a
  24mm field of view; this is not optical zoom;
- **New aspect ratios**: 1:1 and 2.39:1 for photos;
- **JPEG+RAW**: keep the JPEG and save a DNG at the full sensor size;
- LUT catalog management, photo metadata and failure recovery.

> Photo LUTs are currently implemented in **software**; QNN/DSP/GPU hardware
> acceleration has not been brought up yet and may come in a later update.
> Video LUTs are still research, not a stable feature.

### Importing CUBE files

1. Connect the camera over MTP or use a card reader.
2. Find `A5Enhance/LUT/` at the root of internal storage or the SD card; it is
   created after the package is installed.
3. Copy your `.cube` file into that folder.
4. **Reboot the camera.** `photo-enhance` scans the folder during startup; you
   do not need to open the camera LUT menu first.
5. After the scan, open the LUT menu in Photo mode to preview, switch, adjust
   strength and shoot with the LUT applied.

The repository does not ship `.cube` or LUT assets; use your own files.

### 3. Capability packages and a CLI

Features are split into installable packages:

| Package | Purpose |
|---|---|
| `Foundation` | camera-side runtime, install/rollback/recovery |
| `a5CLI` | command-line/agent interface for controlling the camera, not just diagnostics |
| `photo-enhance` | photo LUTs, 2x, 1:1/2.39:1 aspect ratios, JPEG+RAW |
| `devtools-ui` | engineering UI and debug entry points |

Workbench can install, uninstall, roll back and recover packages.

### 4. Build your own capability with AI

The repository contains example packages and SDK notes. You can use an AI
assistant to write a small Python/C feature, package it in the project format,
and install it through Workbench.

Custom packages currently still go through the project's package format and
verification flow; a frictionless "import any unsigned package" flow is still
being simplified. Start with `examples/` and [BUILDING.md](BUILDING.md).

## Who it is for

- photographers who want their own LUTs in Photo mode on an Action 5;
- creators who want a 2x center crop or 1:1/2.39:1 photo framing;
- tinkerers who want a more open camera;
- developers who want to build small capabilities with AI assistance.

You do not need to write code, but you should be comfortable with "connect a
deep-flash cable, enter 9008, tap install". Unlocking and writing partitions are
not risk-free.

## Getting started

1. Download the Android APK or macOS DMG from Releases.
2. Use a deep-flash cable to enter 9008 and follow the on-screen unlock/root flow.
3. Switch to a normal USB 3 data cable and install the `photo-enhance` package.
4. Copy a `.cube` into `A5Enhance/LUT/` and reboot; then choose a LUT in Photo mode.

See [BUILDING.md](BUILDING.md) and [SUPPORT.md](SUPPORT.md) for details.

## Current limits

- Action 5 Pro only: profile `qcs8550_ac204`, firmware baseline
  `ac204-b4deabe-5.15.123-ab602`;
- macOS: Apple Silicon, macOS 13+;
- Android: Android 8.0+, USB Host/OTG;
- photo LUTs are software-only for now, with no hardware acceleration yet;
  video LUTs, more models and other firmware are still research;
- capability packages run as root on the camera; install only what you trust.

## Download and source

- Releases: https://github.com/morningcraft/action5_enhance/releases
- Current version: **0.4.0** (2026-12-01)
- Source: https://github.com/morningcraft/action5_enhance
- License: code GPL-3.0-or-later; documentation CC BY-SA 4.0

## Repository layout

```text
workbench/      Workbench UI, macOS/Android hosts
foundation/     camera-side runtime, EDL preparation and recovery
capabilities/   capability package sources
knowledge/      architecture, safety and pipeline notes
examples/       example capability packages
tests/          tests
```

See [SECURITY.md](SECURITY.md) and [ARCHITECTURE.md](ARCHITECTURE.md).
