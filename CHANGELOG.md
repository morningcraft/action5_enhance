## 2026-12-22 00:34 — 文档同步：教程定稿状态 + GPU LUT 夜探入口

- CURRENT_STATE 顶部补 2026-12-20 教程定稿与 WebP 结果；主研究仓 action_reverse 新增 GPU 硬件加速 LUT 夜探交接，现行停点仍是 KGSL/DT 缺失（不是性能慢）。本轮无代码/版本变化、无设备操作。

## 2026-12-20 晚 — 回原厂入口两系统可见 + 全站 WebP 压缩

- 修「想完全回到原厂状态？」只在 macOS 出现：该段原先落在 footer 后面；现移到 troubleshoot 之后/footer 之前，并在 hero 顶部导航和 macOS/Android route-nav 都加「回原厂」链接。DOM 验证两系统 parent=MAIN,next=footer,visible；导航均可见。
- 全站 34 张截图/实拍转 WebP q80（method6, 1200×900 等原尺寸不变）；更新 HTML/README/PHOTO_SHOTS 引用到 .webp，删除旧 PNG/JPG 对象；icon 保留 PNG。
- 资产 payload 6.79MB→1.77MB（约-74%），总目录 6.9MB→1.9MB；本地/公网全图加载 0 broken/errs，transfer ~1.78MB；?v=10，Cloudflare 40 文件+index=41对象（删旧 34 图对象）。
- 本轮仅文档/教程资源改动，无设备操作。

## 2026-12-20 晚 — 教程小修：可松按钮、QUSB 两次弹窗、C-to-C 重插重试、回原厂说明

- 深刷线：看到 9008/EDL 已连接后明确提醒「可以松开按钮，后面不需要一直按着」；macOS/Android 各一处。
- 删掉两处「FactoryMode 不能判断 Root」长注意和 FactoryMode FAQ（包说明/开关仍留着）。
- macOS 第0步 + FAQ：相机已开机但一直检查不到相机时，重新插拔 USB 数据线再点「重试」。
- Android：QUSB 授权弹窗改为连续出现两次、两次都点「确定」；复选框不必勾（勾了也行）。
- 「正在快充/正在充电」改为 C-to-C 主从握手随机：先拔插重试（约50%一次、通常10次内成功），不要上来就换线换方向；持续失败再检查线/换方向/换线。
- 新文末「想完全回到原厂状态」：查证只做相机「恢复出厂设置」不够，要先在 Workbench「设备状态→更多操作→恢复原厂或回滚本次准备」恢复 ABL/devinfo，再去相机设置恢复出厂。并改“不要乱点”文案。
- ?v=9，Cloudflare 40文件+index=41对象；本地/公网通过。

## 2026-12-20 晚 — 修 macOS Workbench 启动顺序：先普通 USB 连 Action，再开 App

- 用户反馈：macOS Workbench 启动会先 USB 找相机，未连 Action 时一直弹「请用 USB 连接 Action 5 Pro 后重试」；原教程直接让用户取电池进 9008，实际把 App 打不开。
- 新增 macOS 第 0 步：相机开机 → 普通 USB-C 线接 Mac → 打开 Workbench；若提示请用 USB 连接，接好后点「重试」；若弹「检测到其他 ADB 服务」→「结束并重启内置 ADB」。**看到页面后保持 App 开着，拔掉普通 USB 线**，再走第 1 步（关机→取电池→按按钮→深刷线→9008）。
- 新用用户 20:48 截图作 macos-usb-required-dialog.png（黄框重试，50%宽 260）；新增第0步导航、FAQ、meta。macOS 可见 shot 14→15；?v=8；Cloudflare 40文件+index。其它内容未回退。
- 源码依据：workbench/macos/Sources/AppDelegate.swift handleCameras → CameraDiscovery 为空时的该 alert；找到相机后才有 ADB 环境和 ADB 冲突提示。只改教程，不改 macOS 逻辑。

## 2026-12-20 晚 — 教程补深刷线电池流程 + 6张新实拍 + 50%尺寸 + 自包含清理

- 教学修正：进入 9008 必须**先关机取电池** → **先按住深刷线按钮再插相机** → 等到 Workbench 显示 9008/EDL 已连接再松手；写入完成后**拔线→装回电池→普通 USB 线→开机→选仅充电→验证启动/验证 Root**。两个平台的标题、列表、图注、FAQ 全同步。
- 用 6 张新实拍（器材 Mac/Android、取下电池、按按钮、两张 Android QUSB 9008 授权弹窗）；把图片上的 SN 局部遮住；删旧 P1/P2 占位 SVG 与待补章节。FactoryMode 那张未用：代码里需可选工程界面能力包 + Workbench 开关才显示，不是解锁/Root 自动出现（页面加说明，以相机已 Root/Root验证通过为准）。
- 按原图 50% 重设 --shot-w（1200×900→600×450 等）；Android 824×1830 仍由 70vh 屏高上限压到284×620（若按50%宽变412×915反而更大，违背笔记本看全）。删除 Markdown 链接、README LUT 链接、footer docs/Issues、photo-list 等；页面自包含。
- ?v=7；Cloudflare 39 文件 + index（40对象，删旧2 SVG）；本地+公网 Playwright 通过。

## 2026-12-20 — 按每张原图自身 70% 重做截图展示（纠正上一轮统一列宽过小）

- 上一轮统一缩 gallary 列宽导致 1200×900 扩展包图只有 179px；用户指出「1000×1000 应缩成 700×700」是按原图尺寸缩，不是统一列宽。
- 每张 figure 用 `--shot-w=原图宽×0.7` / `--shot-ratio`；CSS width=min(shot-w, 70vh×ratio, 100%)；gallery grid→flex-wrap，取消 574/490 列宽。
- 实测 1200×900→840×630、1200×800→840×561、1200×720→840×505、1180×658→826×461、800×488→560×342、1060×660→742×466、560×790→392×549、756×834→529×583、560×895→392×621；824×1830 长图从 70%宽的1281px 受70vh压到约284×620。
- Android 三状态/三扩展包仍三张同排；Mac 840 图一行一张。1440×900 mac 13 shot maxW840 maxH630；android 19 shot maxH621;1366×768 maxFrac.70；mobile390无溢出。
- `?v=6` 破缓存，Cloudflare 重传35文件+index，证据更新。

## 2026-12-20 — 教程截图缩到 70% + 修正 Android「反充中」说明与权限截图

- 全站截图展示宽度缩到约 70%：三列画廊 820→574px，两列 700→490px，单张 1180→826px，camera-lut 816→571px；补齐 29 个 shot-button class。
- Android 竖屏图加 68vh 高度上限（`min(70%, 68vh×原图比例)`），1440×900 浏览器里最高 606px，整张可看全。
- 纠正「反充中」：是手机在给相机供电，方向正确；「正在快充/正在充电」才是接反。去掉此前错误黄框；重做两张权限弹窗图只需遮 SN 末位（FF/FF23），全文保留；旧 `photo-04-android-reversed.jpg` → `photo-04-android-permission-charging.jpg`。
- style/zoom/assets URL 加 `?v=5` 强制破 Cloudflare 旧 CSS 缓存；重传 35 文件 + index，删旧 reversed 对象。本地+公网 Playwright 通过：mac 13 可见 shot,maxW826; android 19,maxH606(67%vh);0 broken/error，mobile 390 无溢出。
- 证据：release/evidence/2026-12-20_workbench_tutorial/。

## 2026-12-20 — 图文教程再版：先选系统、状态对比图、按需选扩展包、补入实拍

- 首屏先选 macOS / Android，选中后只显示该系统内容；可用 `?os=` 和 localStorage 记忆；删掉原先大标题与「颜色小抄」大段。首页标题缩为一行，首屏即可看到系统选择。
- 两个平台各补 3 张状态对比：未连接 / 普通 USB / 9008；所有截图改为黄框 + 编号 + 动作箭头。新增 macOS「检测到其他 ADB 服务」弹窗截图、确认弹窗文字示意。
- 扩展包改成 4 张功能说明卡，按需选择（Foundation + 照片强化为常见拍照组合），不再让用户全装。Android 分阶段截图 3 列横排，避免过高。
- 用入用户 16:56–16:58 传来的 4 张图：`photo-03-charge-only.jpg`、`photo-04-android-permission.jpg`、`photo-04-android-reversed.jpg`（截图里的序列号已遮住）、`android-real-extensions.jpg`；P1/P2 仍待补。
- 本地/公网 Playwright 通过（mac 13 个可见 shot / android 19、无 console error / 图全载 / 移动 390 无溢出）；Cloudflare 上传 35 文件 + 裸目录 index，删除 3 个旧对象。
- 证据：release/evidence/2026-12-20_workbench_tutorial/。

## 2026-12-20 — 图文教程改为普通用户版：颜色小抄 + 黄色标注截图

- 按用户反馈去掉 Firehose loader / 路线 / SHA-256 / profile 等专业细节；正文改短、改口语，首页为「照着图走，第一次也能装好」。
- 新增「颜色小抄」：绿色=可以继续、转圈=等一下、黄色=先别继续、红色=没成功；点明绿色「普通 USB 已连接」不是 9008。
- 20 张界面截图全部叠加黄色高亮框 + 编号并配上对应图注（19 张流程 + 1 张相机 LUT 菜单）；新增 2 张说明图，移除旧路线截图。
- 已重传 Cloudflare（30 个文件 + 裸目录 index；删除旧 macos-02b-route-materials.png）；本地/公网 Playwright 通过。

## 2026-12-20 — Workbench 完整图文教程（macOS/Android 模拟截图 + 实拍位）

- 新增 docs/tutorial/：从深刷线进 9008、macOS/Android 双路线解锁、换线启动验证、安装四包到 LUT 入门；18 张实际前端模拟状态截图 + 4 个现场实拍 SVG 占位 P1–P4。
- 已发布：https://download.morningcraft.cc/action_enhance/workbench/tutorial/ （29 个文件 + 裸目录 index；Cloudflare latest / 0.5.2.1 索引均加入口）。
- 页面带目录、步骤编号、图注、点击放大（原生 dialog）与移动端适配；README 中英文顶部加 TIP 链接，Cloudflare 最新索引加教程入口。
- 截图方法：0.5.2.1 / 0.5.2 共享前端 + 本地 fixture；Android 状态通过请求 mock 覆盖准备/EDL 响应；未使用真机、未写相机。
- 待补实拍清单：docs/tutorial/PHOTO_SHOTS.md。

## 2026-12-20 — README 增加大疆官方 Action 5 Pro 梅兰竹菊 LUT 下载

- 中英文 README 的“推荐免费 LUT 来源”加入大疆官方 `DJI OSMO Action 5 Pro Rec.709 to Color Grading LUTs.zip` 链接：梅、兰、竹、菊四个 .cube 打包。
- 链接指向 DJI 官方 CDN；ZIP 已核对 5,504,597 bytes、SHA-256 `db76e1d80ecf3a0d97a9f2e34671f32c51d4b2910341d14ae59a50a0fbd9349d`，内部含 Mei/Ju/Zhu/Lan 四个 .cube。仓库不转存该包。
- 说明同步为：标准 Rec.709 / 松下 STD 输入可用；V-Log/HLG 等输入风格不要用。

## 2026-12-20 — Workbench 0.5.2.1（macOS 热修）

- 根因：macOS App 的 WKWebView 没有 `WKUIDelegate`，`window.confirm()` 静默返回 false；“备份并解锁相机”在发 `/api/prepare/unlock` 前就返回，所以点击无反应。Android 已有 `WorkbenchWebChromeClient.onJsConfirm`，同版 Android 正常。
- 修复：AppDelegate 新增 `WKUIDelegate`（alert/confirm，NSAlert，“继续”=true，Esc/取消=false，未知 response=false），交互与 smoke WKWebView 均设置 uiDelegate；smoke 在 WKWebView 内调用 `window.confirm` 并要求 true。
- 修复 fresh 9008 误导：无 boot_session 时统一 bootState 判断，显示“启动验证：尚未开始”、隐藏 verify-boot；`chooseInitialMode()` 不把默认 pending 当真实准备进度；applyCapabilities 不再把 verify-boot 按钮重新显示。
- 发布前独立子 Agent 审计：无 blocker；修了 H1 过期测试（test_workbench_web/test_web_dist）、M1 初始按钮重显、L1 初始模式、N1 confirm 取消映射、verify-release 的 `--macos-only/--expect-version` 与四段版本号显示。
- 版本：macOS `0.5.2.1` / build 2 / 2026-12-20；共享 web_dist_sha256 `336ef5e0…`；DMG SHA-256 `5f872328…`，107,605,048 bytes，ad-hoc 未公证。
- 验证：macOS smoke PASS；`tests/test_web_dist.mjs` PASS；`tests.test_workbench_web` 3/3；`workbench_root_browser.mjs` PASS；`verify-release --macos-only --expect-version 0.5.2.1` pass=12 warn=2 fail=0。
- 仅重发 macOS，Android 0.5.2 仍是最新；证据 `release/evidence/2026-12-20_workbench_0.5.2.1/`。

## 2026-12-09 — Workbench 0.5.2（中英文 + Cloudflare 兜底）

- 首次支持 Workbench 英文 UI：系统语言自动识别 + 顶栏 EN/ZH 切换；macOS/Android 实机通过。
- 在线扩展目录增加 Cloudflare catalog 兜底：GitHub Release → Cloudflare → GitHub raw；Android 实测 GitHub 失败时 source=download.morningcraft.cc。
- 发布路径规范化：Workbench 与各扩展在 GitHub/Cloudflare 使用独立版本目录；catalog 生成器加入 Cloudflare URL 与独立扩展 tag。
- 现有已签 0.5.1 catalog 和可选包已镜像到 Cloudflare；0.5.2 产物 APK f66e20bf… / DMG 2d7972bd…，verify-release pass=22 warn=3 fail=0。
- 未改相机侧 Foundation/a5CLI/photo-enhance/devtools-ui 版本；未实现 Workbench 自身自动更新。

## 0.5.1 — 2026-12-07

- 修复 Android 全新 Root 后首次安装扩展失败的两个独立问题（粉丝 0.4.1 诊断包定位）：
  1. `能力包缺少签名：foundation`：`apply()` 现在允许随包默认包（foundation/a5CLI，按 `assets/a5-packages/build.json` SHA-256 固定、无单独 Ed25519 签名）直接安装，其他包仍必须验签。
  2. `随包能力包验签失败`：0.4.1 APK 缺 `a5-host/capability-release-public.pem`，而 photo-enhance 0.4.4 的随包签名由 capability 私钥签发；0.5.1 同时打包双公钥并逐把尝试验签。
- 构建期防回归（0.5.1 审计后加固）：Android 构建强制重建 `dist/web-dist`；`A5_VERSION`/`A5_RELEASE_DATE` 必填并断言 APK versionName/versionCode；同名产物默认拒绝覆盖；Node Ed25519 门禁 `tools/verify-bundled-packages.mjs` 校验 build.json.sig、默认包 release 签名、可选包双钥任一签名与素材 SHA（不依赖 OpenSSL 3、不静默跳过）。`PackageCatalog` 校验 protocol=2 与默认包齐全；`installSignature()` 改为包自带签名优先，旧 profile 导入记录不再阻断随包 optional。
- 版本：versionName `0.5.1` / versionCode `202612071`；前端标识同步“0.5.1 技术预览”，共享 `web-dist` 重建（`328983e6…`）。
- 回归：新增 `PackageDefaultsInstallTest`（6 项）；全量 JVM **245 tests，0 failures / 0 errors**。
- 候选 APK：`dist/android/Action5Workbench-0.5.1-2026-12-07-public.apk`，SHA-256 `a129a6e0a26847392c3825442025c9b020c9f508d9edf9ef8c34c397c2255572`，证书同 0.4.1/0.5.0，可覆盖安装。
- macOS 0.5.1 已重建并验证：DMG `680c8edf840320e841881350ec581f650353f403aca693933c0b1e9bb521ccce`（106,911,416 B），smoke（app + 挂载 DMG）PASS、verify-release 20 pass/4 warn/0 fail、Node cloud 17/17；记录见 `release/MACOS_0.5.1_VALIDATION_2026-12-07.md`。
- 在线能力包：0.5.0 的 GitHub 目录/下载/导入机制原样继承；0.5.1 Release 需同时上传 `catalog.json(+.sig)` 与两个可选包(+.sig) 并刷新 raw fallback，清单见 `release/CLOUD_RELEASE_CHECKLIST_0.5.1_2026-12-07.md`（资产预览已生成，未上传）。
- 支持记录 / 发布说明：`release/SUPPORT_ANDROID_INSTALL_2026-12-07.md`、`release/RELEASE_NOTES_0.5.1_2026-12-07.md`。

## 0.5.0 — 2026-12-07

- 能力包版本检查/安装切换到 GitHub Release + raw fallback，不再依赖个人站。
- Node/macOS/Android 共享在线目录协议：签名先于解析、30 天有效期、缓存/离线回退、手动重定向、host allowlist、多镜像、SHA-256 + 包签名。
- 在线目录只包含可导入的可选包：photo-enhance、devtools-ui；Foundation/a5CLI 保持随包默认。
- Android 原生 `/api/cloud/*` 与在线面板；外网仅 HTTPS，明文仅 loopback。
- 新增 `CLI_LEGACY`（11 项）/`CLI_041`（12 项）版本化布局。
- 0.5.0 APK `cf4e47fa…`，DMG `2b41d78c…`；macOS smoke PASS，Android JVM 239 项通过。
- a5CLI 仍 0.4.0：旧 release 私钥不在本机，0.4.1 留待后续。

# Changelog

## 0.4.1 — 2026-12-03

### 相机与影像

- photo-enhance 更新到 0.4.4。
- 修复 LUT 菜单文字异常：名称改用 LUT 文件名，不再受 `.cube` 的 `TITLE` 元数据污染；`大师-兰`、`大师-竹` 等不再出现 `3`、乱码或方框。
- 修复 LUT 菜单 Off 后无法重新进入/选中的回退问题：上次样式缺失或不可见时选择第一项可见样式。
- QS 连续切换模式后的语音延迟与前屏只有 liveview、无 icon/触摸是同一问题：前屏 GUI 启动卡在 `GUI_READY`/`GUI_SHOW_SLOT`，没有完成 `GUI_PAGE`。camera lifecycle 现在检测并自动重启 `sub_gui`，等待前屏页面挂载后再判定成功。

### 工作台

- Android 随包能力直接勾选，不再要求手动导入随包 optional 包。
- 修复 Android 无设备/无 Root 时顶部显示原始 JSON 的问题，改为正常的“等待相机连接”。
- Root/扩展包状态自动刷新；安装、卸载、回退后相机重启并自动等待重连。
- 9008 写入前校验目标序列号；空序列号拒绝写入；ADB 首次安装失败、USB 角色错误、C-to-C 主从反接给出明确提示。
- 诊断导出保存到 `Download/Action5Workbench/`，提示缩短。
- macOS 启动自动导入随包 optional 能力，使用 release + capability 两把公钥验签。
- 修复 Workbench 0.4.1 Android 包生命周期中，相机重启后前屏 GUI 未就绪导致安装被误判失败的问题。

### 发布产物

```text
APK 4e29f9c306d57e40b6f27986e8d1c633451a7f57d06a99bd0d32a0d7bb3b5e7b
DMG 7cb60eb2180ec3267a96cb84cce018645996afcf6a1564031fd8ded4f0cd775a
```

APK 内含 Foundation 0.4.2、a5CLI 0.4.0、photo-enhance 0.4.4、devtools-ui 0.4.0。

### 已知边界

- `ui-render` 离屏 GUI 捕获默认禁用；屏幕冻结与其高度相关，尚未作为稳定功能发布。
- a5CLI 0.4.1 诊断增强（`ui-action`、动态屏幕捕获）未纳入本版，仍为 a5CLI 0.4.0。
- macOS 未使用 Developer ID 公证；首次打开按 README 的 Gatekeeper 说明处理。
- Android EDL 写入仍需按设备准备页确认，userdata 默认不写。
