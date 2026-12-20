# Workbench 图文教程 · 验证记录（2026-12-20）

## 交付

- 页面：https://download.morningcraft.cc/action_enhance/workbench/tutorial/
  （另：`/action_enhance/workbench/tutorial/index.html` 相同内容；`tutorial/` 的裸目录对象也为 index 内容）
- 源码提交：`03dd5d5`（`docs: add illustrated Workbench setup tutorial for macOS and Android`），已推 `origin/main`；父提交 `7f85318`。
- 文件：`docs/tutorial/` 29 个（index.html / style.css / zoom.js / README.md / PHOTO_SHOTS.md + 24 个 assets 文件）。
  见同目录 `manifest.json` 的逐文件 SHA-256 / 字节数。
- 入口：中英文 README 顶部 TIP；Cloudflare `workbench/latest/index.html` 与 `workbench/0.5.2.1/index.html` 增加
  `../tutorial/` 链接。
- 截图：18 个可点开放大的界面图（17 张状态图 + 1 张相机 LUT 菜单）；另有 4 个现场实拍 SVG 占位 P1–P4。
- 版本依据：macOS Workbench 0.5.2.1（web_dist_sha256 `336ef5e0…`）、Android 0.5.2（共享前端）。
- 未改应用代码、未连真机、未写相机；截图来自实际 Workbench 前端 + 本地 fixture / 请求 mock 的离线状态。

## 本地验证（Chrome headless + playwright-core）

- 1440×1000：scrollWidth=1440，18 个 `.shot-zoom`，4 个 `.photo-slot`；所有图片加载后 `naturalWidth>0`，无 console error；
  所有 `href="#..."` 均有对应元素；`<dialog id=lightbox>` 点击截图可打开，Escape 可关闭。
- 390×844 (isMobile)：innerWidth=390，scrollWidth=390（修了 footer 长链接的溢出）；无 console error。
- 所有 23 个 img 元素中带 src 的 22 个（18 界面 + 4 占位）加载正常；第 23 个是 lightbox 的空 img（点击后才赋 src）。
- 额外用 HTMLParser 检查：无重复 id、无缺失本地资源。

## 公网验证

- Playwright 直接打开 https://download.morningcraft.cc/action_enhance/workbench/tutorial/ ：
  HTTP 200，title 正确；18 shot-zoom / 4 photo slots；全部图片加载（broken=[]），console_errors=[]；
  lightbox 可开可关；移动 390px 下 scrollWidth=390。
- 公网 `status` 200，title = “Action 5 Workbench 完整图文教程：从深刷线 9008 到扩展安装”。
- 资源：逐文件 curl 29 个（1 秒/次）：28 个第一次 200；style.css 一次 transient 000，随后 3 次连续 200（19575 B，SHA-256
  `fe17d680…` 与本地一致）。另单独重试此前一个 000 的 android-08-installed.png → 200（212976 B）。
- 裸目录 `.../tutorial/` 200（45589 B）；latest 索引 `../tutorial/` 链接存在。
- 详细 JSON：见同目录 `verify.json`。

## 局限 / 待办

- 四个现场实拍（P1 器材平铺、P2 深刷线接相机+按住按钮、P3 USB 菜单“仅充电”、P4 Android OTG + USB 授权）
  仍是 SVG 占位。清单和文件名见 `docs/tutorial/PHOTO_SHOTS.md`；等用户今晚提供照片后替换并重传。
- 截图内示例序列号 `A1B2C3D4`；macOS 截图中的 loader 哈希已按实际要求修改为 b85fb0e6… 文本（界面状态是离线模拟）。
- macOS 的 Firehose loader 不随 DMG 转发；教程里已说明放在 `~/Library/Application Support/Action5 Workbench/Images/`
  并选择「自研工程路线（2026-12-01）」。本任务没有改公开下载包，也没有替用户添加 loader。
