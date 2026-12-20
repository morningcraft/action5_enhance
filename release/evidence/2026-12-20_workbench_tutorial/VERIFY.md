# Workbench 图文教程验证记录 · 2026-12-20 round 6（按每张原图自身的 70%）

上一轮把图统一裁成“容器宽度的 70%”（3列截图变成 179px）过头了；本轮改成每张图按自己的源图像素 ×0.7 算展示尺寸，并取消统一列宽限制。

## 规则

- 每张 figure 的 inline 变量：`--shot-w = round(原图宽 × 0.7)px`，`--shot-ratio = 宽/高`。
- CSS: `width: min(var(--shot-w), calc(70vh * var(--shot-ratio)), 100%)`。
- `.gallery` 从 grid 改成 flex-wrap；不再限制 574/490px 列宽。宽图 840px 时一行一张；高手机图 284px 时 3 张仍在一行。
- 70vh 只用于防止 824×1830 这类长截图在笔记本上装不下：它的理论 70%宽是 577（高 1281），再受 70vh（900 视口=630）压到 284×620。1366×768 时 maxH 537，仍是 70vh。

## 实测（1440×900，Chromium）

- macOS：13 个可见 shot，maxW 840、maxH 630；全部宽图的 `宽/源图宽 = 70%`（1200×900→840×630，1200×800→840×561，1200×720→840×505，1180×658→826×461，800×488→560×342）。
- Android：19 个可见 shot；1060×660→742×466；560×790→392×549；756×834→529×583；560×895→392×621；824×1830→284×620（高 69% 视口）。
- Android 状态 3 张仍同排（stateRows=1），扩展包 3 张仍同排（extRows=1）；Mac 的 840 宽状态图从一行变成三行（stateRows=3），因为 3 张 840 放不进 1180 容器。
- 1440×900：maxFrac Android 0.69；1366×768：maxFrac 0.70、maxH 537、scrollWidth 1366。
- 390×844：innerWidth=scrollWidth=390，最大 shot 宽 362。
- 全部图片滚动后加载：broken=0；console error=0（复测）；lightbox 打开/关闭 OK。
- 静态：29 个 figure 全部拿到 `--shot-w` 变量；重复 id 0；缺失本地资源 0；无旧 reversed 文件引用。

## 公网（Cloudflare）

- 上传 35 文件 + 裸目录 index = 36 对象，无 extras。
- 所有链接 `?v=6`（style.css、zoom.js、全部 assets），破掉上一轮 v=5 的 4 小时 CSS 缓存。
- 公网 1440×900 实测 mac 13 shot maxW 840 maxH 630；android 19 shot maxH 621 maxFrac .69 stateRows1；broken0（复测）；console errs 0（复测）；lightbox true；mobile 390 无溢出；`styles` URL 为 style.css?v=6。
- 上一轮的：按平台切换、0 route before choice、弹窗文案、反充中=正确、正在快充/正在充电=接反、只遮 SN 末位，均保留。
