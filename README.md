**English** | [简体中文](README.zh-CN.md)

<div align="center">

<img src="branding/png/action5-workbench-icon-256.png" width="128" alt="Action 5 Workbench">

<h1>Action 5 Workbench</h1>

<p><b>Turn the Action 5 Pro into a camera that runs your LUTs and your own features.</b></p>
<p>Phone unlock · photo-mode LUTs · 2x · capability packages</p>

[![Release](https://img.shields.io/github/v/release/morningcraft/action5_enhance?label=release)](https://github.com/morningcraft/action5_enhance/releases/latest)
![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-13%2B%20Apple%20Silicon-000000?logo=apple&logoColor=white)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

</div>

> [!WARNING]
> Unofficial project, not affiliated with or endorsed by DJI. Unlocking, writing partitions and installing packages carry risk; read [SECURITY.md](SECURITY.md) first.

## What this solves

The Action 5 has **no in-camera real-time LUT**: you can only apply a LUT in Mimo while exporting after shooting.

Workbench moves that workflow into the camera:

1. Unlock and root once from an **Android phone** or a Mac using a deep-flash cable;
2. install the `photo-enhance` capability package;
3. copy your `.cube` into `A5Enhance/LUT/` and reboot the camera;
4. choose a LUT in **Photo mode**, preview, switch and adjust strength, then shoot with it applied.

> **What is a capability package?** A small feature pack for the camera. Install it to add a feature; uninstall or roll back when you no longer want it.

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

## What you get

| Capability | Experience |
|---|---|
| **Phone unlock/root** | The Android app talks to 9008 over USB Host, reads the camera's stock ABL, derives and writes on-device; no computer, no user-supplied ABL, automatic rollback on failure |
| **Photo-mode LUTs** | In-camera preview, switching and direct output for Photo mode; import `.cube`, adjust strength |
| **2x zoom** | Center crop from the CMOS for an equivalent 2x lossless zoom at 24mm; not optical zoom |
| **Aspect ratios** | 1:1 and 2.39:1 for photos |
| **JPEG+RAW** | Keep the JPEG and save a DNG at the full sensor size |
| **Packages / CLI** | Foundation, a5CLI, photo-enhance, devtools-ui; a5CLI lets you or your own agent control the camera |
| **Build your own** | Examples and an SDK path for AI-assisted capability development |

## Using photo LUTs

### 1. Install the package

Install `photo-enhance` in Workbench. It depends on `Foundation`; Workbench adds the dependency automatically.

### 2. Import a CUBE

1. Connect the camera over MTP or use a card reader.
2. Find this folder at the root of internal storage or the SD card:

   ```text
   A5Enhance/LUT/
   ```

   It is created after the first install.

3. Copy your `.cube` into it.
4. **Reboot the camera.** `photo-enhance` scans during startup; you do not need to open the camera LUT menu first.
5. After the scan, open the LUT menu in Photo mode to preview, switch, adjust strength and shoot.

> The repository does not ship `.cube` files or LUT assets; use your own.

### 3. Current limits

- Photo LUTs are implemented in **software**; QNN/DSP/GPU hardware acceleration has not been brought up yet and may come later.
- Video LUTs are still research, not a stable feature.
- 2x is a center crop, not optical zoom.
- Folder paths can vary across firmware; only the baseline below is supported.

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

## Packages and agents

| Package | Purpose |
|---|---|
| `Foundation` | Camera-side runtime, install/rollback/recovery |
| `a5CLI` | Command-line/agent interface for controlling the camera, not just diagnostics |
| `photo-enhance` | Photo LUTs, 2x, 1:1/2.39:1, JPEG+RAW |
| `devtools-ui` | Engineering UI and debug entry points |

Developers can start with [`examples/`](examples/) and [BUILDING.md](BUILDING.md); custom packages still go through the project's package format and verification flow.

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
