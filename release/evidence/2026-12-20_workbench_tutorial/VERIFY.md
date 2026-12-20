# Workbench 图文教程验证记录 · 2026-12-20 round 8（macOS 启动前置 USB 步骤修正）

## 用户反馈与真实交互

- 用户指出 macOS Workbench 启动前会先做 USB 相机发现：没连 Action 5 Pro 时不会进入主界面，而是循环弹「请用 USB 连接 Action 5 Pro 后重试」。原教程没让 macOS 用户先用普通 USB 连上相机，顺序不对。
- 核对源码：workbench/macos/Sources/AppDelegate.swift 的 handleCameras 在 CameraDiscovery.serials 为空时只显示“请用 USB 连接 Action 5 Pro 后重试”（重试/退出）；找到唯一相机后才 ensureAdbEnvironment()，这时才可能弹「检测到其他 ADB 服务」。顺序与用户描述一致；只改教程，不改 macOS 逻辑。

## 教程改动（macOS）

- 新增第 0 步「先接普通 USB，再打开 macOS Workbench」：相机开机 → 普通 USB-C 线接 Mac → 打开 Workbench。
- 如图弹出「请用 USB 连接 Action 5 Pro 后重试」：接好线/确认开机后点蓝色「重试」；没有连相机时 Workbench 不会打开。
- 识别后如弹「检测到其他 ADB 服务」：点「结束并重启内置 ADB」。
- **看到 Workbench 页面后，保持 App 开着，拔掉普通 USB 线**，接着做第 1 步（关机→取下电池→按住深刷线按钮→插相机→等 9008）。第 1 步第一项也改为「拔掉普通 USB 线，关机，再取下相机电池」。
- 导航新增「0 打开 Workbench」；FAQ 新增「macOS：打开时弹出请用 USB...后重试」，并更新 ADB 弹窗 FAQ 表明顺序。Meta 描述同步。
- 新用用户 20:48 截图：macos-usb-required-dialog.png（520×642，黄框标出重试按钮，50%宽=260）；用它替换旧的单独 ADB prompt 位置，ADB 截图仍在同一步。
- 其它此前内容（电池取下/装回、QUSB 授权、50%原图尺寸、自包含清理、FactoryMode 说明）未回退。

## 本地 / 公网验证（1440×900）

- macOS 含第0步；可见 shot 从 14→15；新弹窗 alertW=260；可见文本包含「先接普通 USB，再打开 macOS Workbench」「请用 USB 连接 Action 5 Pro 后重试」「检测到其他 ADB 服务」；导航有「0 打开 Workbench」。
- 全图片加载：broken 0，console errors 0；lightbox 可开可关；mobile 390 scrollWidth=390。
- 公网 200；style.css?v=8；同样通过；a[href$=".md"]=0。
- 早前测得的 Android 22 shot、尺寸 600 最大宽、70vh 上限等仍保持一致（本轮仅 macOS 开头变更）。
- 文件 40（assets 35 + index/style/zoom/README/PHOTO），R2 40文件 + 目录 index = 41 对象；无 stale extra。

