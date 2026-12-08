# Workbench i18n / Cloudflare fallback 真机测试（2026-12-09）

分支：workbench-i18n-cloud
提交：31888c3（本轮最后一次源码修正前的基础）；本回执随最终修正提交更新。
范围：只测 Workbench 前端/目录；不改相机包，不发布。

## macOS

- 启动更新后的 Action 5 Workbench.app（ad-hoc 重新签名，资源替换为分支 web-dist / local-server / cloud-source / cloud-catalog）。
- 系统语言中文：默认中文（macos-zh.webp）。
- 点击顶栏 EN：切英文，按钮变 ZH（macos-en.webp）；再次点击可切回。
- 动态状态仍有少量中文（USB 状态、数据保护等长句），属词典覆盖缺口，不是语义反转。

## Android

- 设备：无线调试手机 23127PN0CC（houji），用户现场允许 USB 安装。
- APK：Action5Workbench-0.5.1-2026-12-09-public.apk（本地测试版，不发布）。
- 默认系统中文：中文（android-zh.png）。
- 点击顶栏 EN：英文（android-en.png），按钮变 ZH。
- 构建中修复：APK 资产原先只拷 index/app/style，漏 i18n.js，导致启动 FileNotFoundException；现在 assets/web/i18n.js + 服务端 /i18n.js 路由齐全。
- 状态栏英文换行挤压布局已修（移动端按钮换行、connection 不再竖排）。

## Cloudflare fallback

- 代码顺序：GitHub Release → Cloudflare catalog → GitHub raw。
- Node fixture 测试：18 项通过（cloud-source + cloud-catalog）。
- Android 构建时 CloudSourceTest/CloudCatalogTest 通过（Gradle 单元测试，0 failures）。
- 真实成功兜底**尚未验证**：Cloudflare 目前没有 catalog：
  - https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json 返回 404。
  - 需要下一次发布（或用户明确授权把现有已签 0.5.1 catalog 镜像到该路径）后，阻断 GitHub 才能验收 Cloudflare 成功路径。
- 当前不能写成“Cloudflare 兜底已真机成功”。

> 后续已按用户授权把现有已签 0.5.1 catalog 镜像到该路径，并在 Android 上完成真实 GitHub-failure → Cloudflare-success 测试；见下方“Cloudflare mirror and real fallback test”。

## 翻译语义审核

- 已由独立子 Agent 审核：1 严重（模拟设备→Target test）、7 中、13 低。
- 已修：S1、M1、M2、M3、M4 主要状态键、M5 确认文本（含 window.confirm 包装）、M6 目录动态句、M7 busy 句、L9 aria、L13 preserveSpace/全角括号。
- 本轮又补了 friendlyError、prepare 引导、post-write、native 计划、确认对话框等长句；静态 UI 全覆盖，主要动态状态/错误已覆盖。未出现在界面的原始诊断字符串保持中文，属于保留原文而非语义遗漏。

## Cloudflare mirror and real fallback test (same day, after first pass)

- Mirrored the existing signed 0.5.1 catalog (not a new release) to:
  - action_enhance/catalog/v1/catalog.json
  - action_enhance/catalog/v1/catalog.json.sig
- Public verification:
  - JSON HTTP 200, 1253 bytes, SHA-256 386b38b384cf311a45e53fcec594ca4428fb77da743a5258a5027555067926a0 (matches local)
  - signature HTTP 200, 64 bytes (matches local)
- Android real fallback test:
  - started a local CONNECT proxy that returns 502 for github.com/githubusercontent.com but tunnels download.morningcraft.cc;
  - set Android global proxy to 127.0.0.1:18888 via adb reverse, cleared cloud cache, called /api/cloud/check;
  - response: source="download.morningcraft.cc", stale=false, expired=false, packages resolved (devtools-ui 0.4.0, photo-enhance 0.4.4);
  - proxy removed and global http_proxy restored to :0 after test.
- This proves the GitHub-failure → Cloudflare catalog success path on Android. It does not prove Cloudflare package download because the signed catalog URLs still point to GitHub; package mirroring will be part of the next release.

## Final macOS UI pass

- Rebuilt/copied final web-dist and backend files into the macOS app; toggled EN.
- Visible English: header, workflow, notice, device preparation, USB status, data protection, boot verification; no obvious remaining Chinese in the tested view.
- Native macOS window title label fixed from "macOS 应用版" to "macOS" in AppDelegate and rebuilt; final English screenshot macos-final-en.webp.

### Package mirror (same authorization)

- Mirrored existing signed optional packages to the new versioned layout:
  - action_enhance/extensions/devtools-ui/0.4.0/<archive> and latest/
  - action_enhance/extensions/photo-enhance/0.4.4/<archive> and latest/
  - each with .sig
- Public verification: HTTP 200; photo-enhance 0.4.4 SHA-256 94de0113… matches catalog/source.
- The existing signed catalog still points package URLs at GitHub; Cloudflare package URLs become authoritative only in the next release/catalog regeneration.
