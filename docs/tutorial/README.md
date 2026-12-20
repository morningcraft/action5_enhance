# Action 5 Workbench 图文教程

- 页面：`index.html`（部署后：https://download.morningcraft.cc/action_enhance/workbench/tutorial/）
- 第一屏先选系统：**macOS** 或 **Android**；选一个后只显示该系统的步骤与图片。支持 `?os=macos` / `?os=android` 和 localStorage 记忆。
- 内容：状态对比（未连接 / 普通 USB / 9008）→ 解锁 → 换线验证 → 按需选扩展包 → 拍照 LUT；含确认弹窗提示、Android 反充中（正确状态）与 USB 权限弹窗实拍。截图逐张按自己原图像素 ×70% 展示（如 1200×900→840×630、1180×658→826×461、800×488→560×342）；824×1830 的 Android 长图再由 70vh 屏高上限压到约 284×620，避免笔记本看不全。
- 界面截图：`assets/macos-*.png`、`assets/android-*.png`，由实际前端 + 本地 fixture 状态生成；已加黄框、数字、按钮箭头。示例序列号 A1B2C3D4。
- 用户提供的实拍：P3 的 `photo-03-charge-only.jpg`、P4 的 `photo-04-android-permission.jpg` / `photo-04-android-permission-charging.jpg`，另用 `android-real-extensions.jpg`；都做了裁切、标注。SN 仅遮末尾几位（FF / FF23），弹窗正文保留。
- 仍待补：P1 / P2（`photo-01-kit.svg`、`photo-02-deep-flash.svg`），见 [PHOTO_SHOTS.md](PHOTO_SHOTS.md)。
- 页面是自包含静态站：`index.html` + `style.css` + `zoom.js` + `assets/`，无外部 CDN 依赖。
