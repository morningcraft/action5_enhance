# Action 5 Workbench 图文教程（最终用户版）

- 页面：`index.html`
- 线上：https://download.morningcraft.cc/action_enhance/workbench/tutorial/
- 第一屏先选 **macOS** 或 **Android**，之后只显示该系统的步骤和图片（支持 `?os=macos` / `?os=android` 和 localStorage 记忆）。
- macOS 特例（第 0 步）：Workbench 启动时会先找 USB 相机——先让 Action 开机、用普通 USB-C 线连到 Mac 再打开。若弹「请用 USB 连接 Action 5 Pro 后重试」→ 接好后点「重试」；若弹「检测到其他 ADB 服务」→「结束并重启内置 ADB」。窗口打开后**保持 App 开着，拔掉普通 USB 线**，再走下面的流程。
- 主流程：准备器材 → macOS 先普通 USB 打开 App（Android 直接开始）→ 关机取电池 → 按住深刷线按钮插线 → 等 9008/EDL 已连接（Android 还有 QUSB 授权弹窗）→ 写入解锁 → 拔线 → 装回电池 → 普通 USB 线开机 → 启动验证 / 验证 Root → 按需选扩展包。
- 图片展示尺寸 = 每张图自身 source width × 0.5（`--shot-w`）；并用 70vh 限制超高手机图，保证笔记本屏内能看完整张。全站截图/实拍已转 WebP（q80），总资源 6.7MB→约1.9MB。例：1200×900→600×450，1180×658→590×329，800×488→400×244；824×1830 受 70vh 限制→约284×620。
- 页面自包含：不再链接 `PHOTO_SHOTS.md`、README 或 GitHub docs 等 Markdown。旧的 P1/P2 占位、待补照片章节已删除。
- 小修正：看到 9008/EDL 后明确可松开深刷线按钮；Android 的 QUSB USB 授权窗会连续出现两次，两次都点「确定」；「正在快充／正在充电」改成 C-to-C 握手随机性（先拔插重试，别直接换线）；删掉 FactoryMode 判断/FAQ；加 USB 数据线重插提示和最终回原厂步骤（Workbench 恢复原厂/回滚 → Action 恢复出厂设置）。
- 未采用 FactoryMode 实拍：当前代码里 FactoryMode 需要可选「工程界面能力包」+「显示 FactoryMode 和工程调试页」开关（默认关），仅解锁/Root 不会自动显示；不能用它判断 Root。页面以 Workbench 的「相机已 Root / 启动验证通过 / Root 验证通过」为准。

## 文件

- `index.html` / `style.css` / `zoom.js`
- `assets/`：所有界面截图、实拍以及 annotation 后的成品。
- 图片内部来源和遮挡记录：`PHOTO_SHOTS.md`（仅供维护，不在页面链接）。
- 注：`README.md` 与 `PHOTO_SHOTS.md` 是维护文档，不是用户教程正文。
