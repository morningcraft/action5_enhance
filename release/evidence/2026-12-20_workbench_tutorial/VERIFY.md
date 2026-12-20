# Workbench 图文教程验证记录 · 2026-12-20 round 5

接续 6a5f83c（platform-first 重做）之后的两次用户反馈：截图展示尺寸缩到约 70%，手机竖图必须在笔记本屏内看到完整高度；并纠正 Android「反充中」理解与重做权限弹窗截图。

## 本轮改动

- 所有截图按约 70% 展示：`.gallery--3` 820→574px，`.gallery--2` 700→490px；一般单张 `shot` 1180→826px（=70%）；camera-lut 816→571px；其他窄单图按各自 70% 设置。
- 手机竖屏高度限制：`.shot--w588` / `.shot--w540` / `.shot--w403` 的最大宽度用 `min(原70%宽, 70%, calc(68vh × 原图宽/高))`，在 1440×900 时最大高度 606px（67%视口）；全部 Android 图 `max height / viewport = 0.67`，不超过屏高。
- 补回缺失的 `.shot-button` class（全部 29 个 zoom 按钮）。
- 纠错：`反充中` = 小米手机在给相机供电，是正确方向。若显示「正在快充 / 正在充电」才是手机在充电、方向接反，要拔线重插。移除了之前对「反充中」的错误黄框和高亮。
- 重做两张权限截图（从 Downloads 原始文件重新出）：只遮 SN 末尾少量字符（42 号图遮 FF 两位，44 号图遮 FF23 四位），弹窗文字完整保留；黄框和箭头指向「确定」。
- 原错误命名的 `photo-04-android-reversed.jpg` 改新名 `photo-04-android-permission-charging.jpg`，旧对象从 R2 删除。
- 给 style.css / zoom.js / 图片引用加 `?v=5` 缓存破旧（否则 Cloudflare 会把旧 CSS 缓存 4 小时）。

## 本地 + 公网（Chromium 1440×900）

- 无 query：`data-os` 未设置、2 个选择按钮、0 route 可见；29 个 shot 均有 `shot-button shot-zoom`。
- 点 macOS：1 route、13 可见 shot、maxW 826、maxH 551；gallery 宽 [490, 574, 490, 574]。
- `?os=android`：1 route、19 可见 shot、maxW 571、maxH 606、maxFrac 0.67；错误旧文完全消失；正确说明出现。
- 图片全量 load：0 broken；console error 0；lightbox 可开可关；390×844 手机无横向溢出（390/390）；移动 Android 最大显示宽 253 高 551。
- 静态：无重复 id，无缺失本地资源，30 个资产文件全被引用，无一未用；`android-reversed` 无残留。
- 公网重传后：200，h1 正常；mac 13 shot maxW 826 maxH 551 → gallery 宽 [490,574,490,574]；Android 19 shot maxW 571 maxH606 maxFrac.67；各图片加载 0 broken、0 console error；新增 charging 图片 loaded naturalWidth 560；旧文案 false；lightbox true；mobile 390 无溢出。
- R2：35 个文件 + 裸目录 index = 36 个对象；删除旧 `photo-04-android-reversed.jpg`。此前的旧占位/旧截图删除记录仍在上一版证据里。
