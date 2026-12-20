**English** | [简体中文](README.zh-CN.md)

<div align="center">

<img src="branding/png/action5-workbench-icon-256.png" width="128" alt="Action 5 Enhance">

<h1>Action 5 Enhance</h1>

<p><b>Discover and extend the capabilities of the DJI Osmo Action 5 Pro.</b></p>
<p>Workbench · photo-enhance · a5CLI · architecture notes</p>

[![Release](https://img.shields.io/github/v/release/morningcraft/action5_enhance?label=release)](https://github.com/morningcraft/action5_enhance/releases/latest)
![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-13%2B%20Apple%20Silicon-000000?logo=apple&logoColor=white)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

</div>

> [!WARNING]
> Unofficial project, not affiliated with or endorsed by DJI. Unlocking, writing partitions and installing packages carry risk; read [SECURITY.md](SECURITY.md) first.

> [!TIP]
> New to Workbench? Read the **[step-by-step illustrated guide](https://download.morningcraft.cc/action_enhance/workbench/tutorial/)** — screens from the actual Workbench UI, both macOS and Android routes, and what to do next at every step.

## What this repository is

`action5_enhance` is **not a single app**. It is the full collection of work around discovering and extending the Action 5 Pro.

It maintains three things:

- **capability components** that have been validated and can be installed/rolled back;
- a **workbench** for flashing, unlocking, installing and recovering;
- continuously updated **architecture, capability boundaries and field notes**.

### Released capabilities

| Component | Type | What you get |
|---|---|---|
| **Workbench** | Desktop + Android host | Flash/unlock from a phone or Mac, install packages, roll back and recover |
| **Foundation** | Camera-side runtime | Install, dependency, rollback and recovery base for packages |
| **photo-enhance** | Camera capability package | Photo LUTs, 2x, 1:1/2.39:1, JPEG+RAW |
| **a5CLI** | Camera CLI / agent interface | Lets you or your own agent control the camera, not just run diagnostics |
| **devtools-ui** | Camera capability package | Engineering UI and debug entry points |

`knowledge/` keeps architecture, pipelines, safety boundaries and field notes. It is not a released feature, but it is updated as the project progresses.

Current version: **0.5.2.1** (2026-12-20, macOS hotfix; Android 0.5.2).

## Core capabilities

### Workbench: a workbench for flashing, unlocking and installing

Workbench brings the terminal steps into one UI:

- an Android phone connects to 9008 over USB Host, reads the stock ABL, derives and writes on-device;
- the macOS host provides the same install, rollback and recovery entry points;
- no user-supplied ABL; failures roll back;
- switch to a normal USB 3 cable to install packages and inspect the camera.

### photo-enhance: pushing photo capabilities forward

The Action 5 has **no in-camera real-time LUT**: you can only apply a LUT in Mimo while exporting after shooting.

`photo-enhance` extends **Photo mode**:

- **in-camera LUT preview, switching and direct output**: import a `.cube`, choose a look, adjust strength, and shoot with it applied;
- **2x zoom**: center crop from the CMOS for an equivalent 2x lossless zoom at 24mm; not optical zoom;
- **new aspect ratios**: 1:1 and 2.39:1 for photos;
- **JPEG+RAW**: keep the JPEG and save a DNG at the full sensor size;
- LUT catalog management, photo metadata and failure recovery.

> Photo LUTs are currently implemented in **software**; QNN/DSP/GPU hardware acceleration has not been brought up yet and may come later. Video LUTs are still research.

### a5CLI: a CLI for VibeCoding and agents

`a5CLI` is more than diagnostics. It lets you or your own agent operate the camera:

- read state, switch modes, change parameters, trigger actions;
- serve as the landing point for VibeCoding: use AI to write scripts/capabilities and install them back through the CLI or a capability package;
- share the same install/rollback boundaries as Workbench and Foundation.

### Foundation / devtools-ui

`Foundation` runs packages on the camera, handles dependencies and recovery; `devtools-ui` provides the engineering UI and debug entry points. They are usually not used directly, but they determine whether packages install and roll back reliably.

## Screenshots

<table>
  <tr>
    <td width="64%" valign="top">
      <img src="docs/images/workbench-desktop.png" alt="Workbench desktop UI">
      <br><sub><b>Workbench</b>: install, roll back and recover capability packages</sub>
    </td>
    <td width="36%" valign="top">
      <img src="docs/images/workbench-mobile.png" alt="Mobile UI">
      <br><sub><b>Mobile</b>: the same responsive UI, usable with one hand</sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/images/camera-lut-menu.png" alt="In-camera LUT menu" width="72%">
      <br><sub><b>In-camera LUT menu</b>: switch looks, adjust strength, confirm</sub>
    </td>
  </tr>
</table>

<sub>Desktop/mobile screenshots show local demo mode; the camera menu is a real-device capture.</sub>

## Using photo LUTs

### 1. Install the package

Install `photo-enhance` in Workbench. It depends on `Foundation`; Workbench adds the dependency automatically.

### 2. Import a CUBE

1. Connect the camera over MTP or use a card reader.
2. Find `A5Enhance/LUT/` at the root of internal storage or the SD card; it is created after the first install.
3. Copy your `.cube` into it.
4. **Reboot the camera.** `photo-enhance` scans during startup; you do not need to open the camera LUT menu first.
5. After the scan, open the LUT menu in Photo mode to preview, switch, adjust strength and shoot.

> The repository does not ship `.cube` files or LUT assets; use your own.

### Recommended free LUT sources

- [Songying Club / 松下影像 real-time LUT library](https://www.panasonicshuma.cn/RealtimeLUTLibrary/list.aspx?lcid=113)
- [DJI official Action 5 Pro Rec.709 to Color Grading LUTs (Mei, Lan, Zhu, Ju; ZIP)](https://terra-1-g.djicdn.com/851d20f7b9f64838a34cd02351370894/AC204%E8%BD%AF%E4%BB%B6/%E5%A4%A7%E5%B8%88%E6%BB%A4%E9%95%9C/DJI%20OSMO%20Action%205%20Pro%20Rec.709%20to%20Color%20Grading%20LUTs.zip)

**Use LUTs made for standard Rec.709 / Panasonic STD (Standard) input.** The DJI official pack above is Rec.709 → Color Grading and fits this path. Do not use LUTs made for V-Log, HLG or other input styles: the current photo LUT path expects standard RGB/709 input, and a mismatched input will produce wrong colors. Download the `.cube` and copy it into `A5Enhance/LUT/` as described above.

## Quick start

| Step | What to do |
|---|---|
| **1. Unlock** | Use a deep-flash cable to enter 9008; follow the Android app or Mac flow to unlock and root |
| **2. Install** | Switch to a normal USB 3 data cable and install `photo-enhance` |
| **3. Use** | Copy a `.cube` into `A5Enhance/LUT/`, reboot, then pick a LUT in Photo mode |

## Download

**[Go to the latest release](https://github.com/morningcraft/action5_enhance/releases/latest)**

- Android APK: Android 8.0+, USB Host/OTG required; no phone root required;
- macOS DMG: Apple Silicon, macOS 13+; Node/Python/adb are bundled, no external runtime setup.

> The macOS app is ad-hoc signed and not notarized. If macOS blocks it, allow it in System Settings → Privacy & Security, or right-click the app and choose Open.

## Supported range

| Item | Range |
|---|---|
| Camera | Action 5 Pro, profile `qcs8550_ac204`, firmware baseline `ac204-b4deabe-5.15.123-ab602` |
| Android | 8.0+, USB Host/OTG |
| macOS | 13+, Apple Silicon (M1/M2/M3/M4) |
| Video LUT | Not stable yet |
| Other models/firmware | Unverified |

## Developers

- Capability examples: [`examples/`](examples/)
- Build and test: [BUILDING.md](BUILDING.md)
- Architecture and boundaries: [`knowledge/`](knowledge/)
- Camera-side SDK/runtime: [`foundation/`](foundation/)

Custom packages still go through the project's package format and verification flow; a frictionless "import any unsigned package" flow is still being simplified.

## Safety

- Capability packages run with **root** privileges on the camera; install only what you trust.
- Power loss or mistakes during EDL/unlock/recovery can make the camera unbootable; keep stock backups.
- Do not commit vendor firmware, Firehose loaders, ABL images, user data or signing private keys.

See [SECURITY.md](SECURITY.md) and [knowledge/SAFETY.md](knowledge/SAFETY.md).

## Repository layout

```text
workbench/      Workbench UI, macOS/Android hosts
foundation/     camera-side runtime, EDL preparation and recovery
capabilities/   capability package sources
knowledge/      architecture, safety and pipeline notes
examples/       example capability packages
docs/           README screenshots
```

## License

Code is **GPL-3.0-or-later**; documentation and diagrams are **CC BY-SA 4.0**. See `LICENSE`, `LICENSES/`, `NOTICE.md` and `THIRD_PARTY.md`.
