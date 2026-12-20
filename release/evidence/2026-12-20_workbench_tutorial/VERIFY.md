# Workbench 图文教程验证记录 · 2026-12-20 round 7（深刷线电池流程 + 新实拍 + 50% 尺寸 + 自包含清理）

## 本轮改动

- **深刷线动作**（两个平台同步）：先关机→取下相机电池→先按住深刷线按钮→再把 Type-C 插进相机→一直按到 Workbench 显示「9008/EDL 已连接」再松手。写入完成前电池不装回。
- **写后动作**：写入完成→拔掉深刷线→**把电池装回相机、盖好电池盖**→换普通 USB-C 数据线→按电源键开机→等 30–60 秒→相机 USB 菜单选「仅充电」。两个平台的大小标题、步骤列表、图注、FAQ 均同步。
- **Android QUSB 授权**：新增 9008 的 QUSB 系统弹窗（1 允许访问 → 确定，2 要打开工作台 → 确定）。普通 USB 的 Osmo 权限窗收进可展开 FAQ。
- **7 张新照片**：使用 6 张（macOS/Android 器材、取下电池、按住按钮、两张 QUSB 弹窗），替换 P1/P2 占位 SVG 并删除占位。MVIMG_20261220_201927.jpg（FactoryMode 画面）未使用。
  - 原因：当前代码里 FactoryMode 来自可选「工程界面能力包」，且还要在 Workbench 里开启「显示 FactoryMode 和工程调试页」开关（默认关）；仅解锁并不自动显示。以「相机已 Root / 启动验证通过 / Root 验证通过」为准。页面加入此说明与 FAQ。
- **50% 尺寸**：每张图 shot-w = 原图宽 × 0.5（1200×900→600×450；1180×658→590×330；800×488→400×244；1060×660→530×330；600×1114→300×555；900×1200→450×599；1200×1260→600×619/630）。Android 824×1830 原已受 70vh 屏高限制为约284×620；按50%原图宽会是412×915且更大，与“笔记本看完整高度”冲突，因此那些高图保持屏高上限 284×620，不再放大。
- **自包含清理**：删除 photo-list 章节、P1/P2 待补、PHOTO_SHOTS 链接、README LUT 推荐链接、footer docs/Issues 链接、hero GitHub 链接；href$=".md" = 0。页面只保留下载/官方 LUT 等必要外链。删除 photo-01-kit.svg、photo-02-deep-flash.svg。
- **缓存**：所有样式、脚本、资源 URL 用 ?v=7。Cloudflare 39 文件 + 裸目录 index = 40 对象；删除 2 个旧 SVG。

## 本地 & 公网（Chromium 1440×900）

- 无 OS：0 route 可见；点 macOS 后 14 个可见 shot（多了 new kit 与2张动作照）；maxW 600、maxH 599；含「先取下相机电池」；旧「把深刷线接到 Mac 和相机」不存在。
- Android：22 个可见 shot；maxW 600、maxH 630、maxFrac 0.70；含 QUSB 与电池文字。
- 所有图片加载（包括新实拍与 QUSB 图）：broken 0；console errs 0；lightbox 打开正常；查看 details 后图片全载（35 loaded）。
- 1366×768：Android maxFrac .70，scrollWidth=1366；390×844：scrollWidth=390，无溢出。
- 静态：无重复 id，无缺失资源；34 个资产全部引用。
- 公网 200；style.css?v=7 生效；同样通过上述检查；a[href$=".md"] = 0；details / dialog 正常。
