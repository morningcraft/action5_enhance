# Workbench 0.5.2.1 发布回执

日期：2026-12-20
状态：已发布（GitHub Release + Cloudflare R2）

## 版本与提交

- 版本：0.5.2.1（macOS 热修；Android 0.5.2 保持最新，未重发 APK）
- Release tag：v0.5.2.1（annotated tag）
- Release commit：0c5b7efd9db54e847aa2d1c9301b1f8d874b583f
- GitHub Release：https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.2.1
- latest：v0.5.2.1（非 draft、非 prerelease）
- 发布时 main / release commit：0c5b7ef（7b01c4e 已合入）

## 产物

| 产物 | SHA-256 |
|---|---|
| Action5-Workbench-0.5.2.1-2026-12-20-macOS.dmg | 5f87232808f5ee156531509bb7e9239c2dce19b641e132ca0407eda95889ece2 |
| SHA256SUMS-0.5.2.1.txt | 见文件（275 bytes） |
| catalog.json | d39f2bedbc406d412f52399dee7d66482d7b288993525cba7ac50527fd08b034 |
| catalog.json.sig | 0173d42d9aef789e1b38de561650f7b49e6604d41269ce9a2e0ac7ff965f86ad |
| RELEASE_NOTES_0.5.2.1_2026-12-20.md | 6e6faa10c64a684d8058c661d02d8887522b39c902bb8f1a0da094a98e73296c |

- DMG：107,605,048 bytes；CFBundleShortVersionString=0.5.2.1，CFBundleVersion=2；ad-hoc 签名、未公证。
- web_dist_sha256：336ef5e04952292ce9fb64edb45ee6213f00310284de31ab519fe6ed7ce911c4。
- verify-release（macos-only）：pass=12 warn=2 fail=0；warn 仅为 ad-hoc 未公证/Gatekeeper rejected 的已知边界。
- Android：无新 APK；Android 0.5.2 仍为最新 android 版本。未改相机侧包版本。

## GitHub

- Release v0.5.2.1 已设为 Latest。
- 资产：DMG、SHA256SUMS-0.5.2.1.txt、catalog.json、catalog.json.sig、RELEASE_NOTES_0.5.2.1_2026-12-20.md。
- 公网下载 DMG SHA-256 与本地一致：5f87232808f5ee156531509bb7e9239c2dce19b641e132ca0407eda95889ece2。
- `releases/latest/download/catalog.json` / `.sig` 仍为已签的 photo-enhance 0.4.14 catalog（d39f2bed… / 0173d42d…），未丢失 latest catalog。

## Cloudflare R2

- 版本目录：https://download.morningcraft.cc/action_enhance/workbench/0.5.2.1/index.html
  - index.html、DMG、SHA256SUMS-0.5.2.1.txt、RELEASE_NOTES_0.5.2.1_2026-12-20.md；旧 0.5.2 目录保留。
- latest 索引：https://download.morningcraft.cc/action_enhance/workbench/latest/index.html
  - latest/index.html 已更新到 0.5.2.1；latest 新资产已上传；Android 链接指向 0.5.2 原 APK。
- 公网 HEAD/GET：版本 index、latest index、SHA、notes 均 HTTP 200；Cloudflare DMG 公网 SHA-256 与本地一致。
- catalog/v1/ 未改动（仍是当前已签 catalog：photo-enhance 0.4.14）。

## 证据

- release/evidence/2026-12-20_workbench_0.5.2.1/AUDIT.md
- release/evidence/2026-12-20_workbench_0.5.2.1/VERIFY.md
- release/evidence/2026-12-20_workbench_0.5.2.1/verify.json、manifest.json
- release/RELEASE_NOTES_0.5.2.1_2026-12-20.md
