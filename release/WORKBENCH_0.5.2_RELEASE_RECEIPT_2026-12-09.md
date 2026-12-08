# Workbench 0.5.2 发布回执

日期：2026-12-09
状态：已发布（GitHub Release + Cloudflare R2）

## 版本与提交

- 版本：0.5.2
- Release tag：v0.5.2
- Release commit：680fea93e5f0207e658547cedde263307ed11ed4
- 发布后 main：b3523f0（raw catalog fallback 更新）
- GitHub Release：https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.2
- latest：v0.5.2（非 draft、非 prerelease）

## 产物

| 产物 | SHA-256 |
|---|---|
| Action5Workbench-0.5.2-2026-12-09-public.apk | f66e20bfe99346905015c7010829fa75cdd0f68af0958d6c95b7da0a7049b1a3 |
| Action5-Workbench-0.5.2-2026-12-09-macOS.dmg | 2d7972bdd7155e22d437b5c2ec386d3f574501a07d03a5b9a272a2f12b40a988 |
| catalog.json | ffdf00d2201b00000b1f746472c53e9d2979008a89d3fd43b75e800cd7ae13e2 |
| catalog.json.sig | 2998a9f7436458c899739805a865403449776f7b500c1f70e84a95b086801ef2 |

- APK：v3.2 hybrid 签名（EC P-384 + ML-DSA-65）
- DMG：ad-hoc 签名，未公证；Gatekeeper 会提示
- verify-release：pass=22 warn=3 fail=0
- 双平台 web_dist_sha256 一致：8e8eeadcf119a797717e3cba81d42cb3eef98461b0b41b2fc7cfd0c8949f21f1

## Cloudflare

- 索引页：https://download.morningcraft.cc/action_enhance/workbench/0.5.2/index.html
  - APK / DMG / SHA256SUMS / 发布说明
- latest 索引：https://download.morningcraft.cc/action_enhance/workbench/latest/index.html
- catalog：https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json
- catalog 签名：https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json.sig
- 公网校验：APK/DMG/catalog/sig 均 200；APK/DMG SHA-256 与本地一致；catalog SHA 与本地一致。

## 扩展独立 release

- ext-devtools-ui-v0.4.0
- ext-photo-enhance-v0.4.4
- 两者均带包与 .sig；不是 latest，latest 仍是 v0.5.2。

## Raw fallback

- main 的 capability-catalog/v1/catalog.json 与 .sig 已更新为 0.5.2 catalog；
- raw URL 公网 SHA 与 release catalog 一致。

## Android 实机安装说明

- 已在用户手动确认后成功安装正式签名 0.5.2 APK；versionName=0.5.2、versionCode=202612091。
- 安装后实机启动正常；系统中文默认，顶栏 EN 可切英文（截图 evidence/android-0.5.2-installed-en.png）。
- 首次 incremental install 报 V4 证书块错误，Streamed Install 自动回退并成功；不影响发布 APK 的 v3.2 签名校验。

## 已知边界

- macOS DMG 为 ad-hoc、未公证。
- APK 内置 Qualcomm Firehose loader，公开再分发许可风险由发布方承担。
- 原始诊断/日志字段可能保留中文原文。
- Workbench 自身自动更新未实现。
