# Workbench 图文教程 · 最终验证记录（2026-12-20，platform-first 版）

## 这版结构

- 首页 = 缩小后的 hero + 第一屏系统选择：`macOS` / `Android`。选择后 `html[data-os]` 生效，只显示对应 route；另一个平台的 route、图、下载卡、FAQ 都隐藏。可用按钮切换，也支持 `?os=macos` / `?os=android` 和 localStorage 记忆。
- 原「看颜色」大段完全删除。
- 两个平台的 route 各含：3 张状态对比（未连接 / 普通 USB / 9008）→ 解锁（带确认窗文字）→ 换线 → 验证成功；Android 另有「反充中」与 USB 权限实拍。
- 扩展包改为功能说明卡（Foundation / 照片强化 / a5CLI / 工程界面能力包），讲清各自作用与建议，用户自选；不再指导全装。
- 所有展示截图均有黄框 + 编号；按钮/标签动作项加橙色箭头（仅动作项；状态框不抢文字）。
- 已用用户补充的 4 张图：P3 仅充电菜单、Android USB 权限弹窗（序列号遮住）、Android 反充错误状态（序列号遮住）、Android 真机扩展包页。
- 仍待补 P1 / P2（两个 SVG 占位）。

## 本地验证（Chrome + playwright-core）

- 无 `data-os`：可见 `.route` = 0，`#before` hidden，明确先用 picker。
- 点 macOS 后：`data-os=macos`，`?os=macos`，只 1 个 route 可见；mac route innerText 不含 Android；可见 `.only-android` = 0；可见 `.shot-zoom` = 13。
- 直接打开 `?os=android`：`data-os=android`，只 1 个 route 可见；macOnly visible = 0；Android innerText 不含 macOS；可见 `.shot-zoom` = 19。
- 两者全部图片（含新实拍）在滚动后 `complete && naturalWidth>0`：broken=[]；console error=0；正文技术词检测 false（无 Firehose、SHA-256、qcs8550、devinfo、userdata、profile）。
- lightbox 可开 / Esc 可关；1440×1000 与 390×844 下 scrollWidth=innerWidth（390/390）。
- 静态：重复 id 0，缺失本地资源 0；`.shot-zoom` 全页合计 29（只显示选中平台）。

## 公网验证（Cloudflare）

- 无 query 打开 https://download.morningcraft.cc/action_enhance/workbench/tutorial/ → HTTP 200，h1「第一次用 Workbench，照着图走。」，2 个系统选择按钮，初始未选。
- 点击 macOS → data-os=macos，1 路由，13 可见截图；所有图片加载，broken=0；console errors=0，jargon=false；dialog 可开。点击 Android query → data-os=android，1 路由，19 可见截图；图片全载；无 console error。
- 移动 390：mac / android 均 innerWidth=scrollWidth=390。
- R2：tutorial/ 36 个对象 = 35 个文件 + 裸目录 index；已删除旧 `android-06-extensions.png`、`photo-03-charge-only.svg`、`photo-04-android-otg.svg`（以及此前旧 route 截图）。
- Cloudflare 统计见 `verify.json` 与 `manifest.json`。

## 照片处理

- 4 张用户原图从 `~/Downloads` 取用，未改原文件。
- P3: `photo-03-charge-only.jpg` 1200×800，黄框/箭头标「仅充电」。
- P4: `photo-04-android-permission.jpg` 1060×660，遮序列号，黄框/箭头标「确定」。
- P4 错向：`photo-04-android-reversed.jpg` 560×790，遮序列号，黄框标「反充中」。
- 补充：`android-real-extensions.jpg` 560×895。
- `macos-adb-conflict.png` 为用户提供的 macOS「检测到其他 ADB 服务」截图（已有橙色箭头框），放在 macOS 路线开头。
