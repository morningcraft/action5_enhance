# 实拍素材记录（维护用；教程页面不链接本文件）

最后更新：2026-12-20 晚。页面现在已经自包含，不链接任何 Markdown 文件。

## macOS 开机门槛补充截图（20:48 收到）

- 附件 `2a3e9af45a...`（520×642）→ `assets/macos-usb-required-dialog.webp`：未用 USB 连相机就打开 macOS Workbench 时的「请用 USB 连接 Action 5 Pro 后重试」。加黄框到蓝色「重试」按钮，用作第 0 步配图（50% 宽 = 260px）。
- 修改说明：macOS Workbench 启动要求先发现 USB 相机；教程加入第 0 步「先接普通 USB → 打开 → ADB 弹窗→点结束并重启；之后保持 App 开着，拔掉普通 USB 线再关机取电池」。实际交互来自 `workbench/macos/Sources/AppDelegate.swift`（CameraDiscovery 为空→这个弹窗，确认相机后才 ensureAdbEnvironment → ADB 弹窗）。


## 本轮 7 张 Downloads 原片

| 原片 | 成品 | 用途/处理 |
|---|---|---|
| `MVIMG_20261220_201516.jpg` | `assets/photo-01-kit-mac.webp` | macOS 准备器材（1200×900）；黄框 1 深刷线 / 2 普通 USB-C 数据线 / 3 Action 5 Pro |
| `MVIMG_20261220_201613.jpg` | `assets/photo-01-kit-android.webp` | Android 准备器材（1200×900）；增加 4 Android 手机 |
| `MVIMG_20261220_201741.jpg` | `assets/photo-02-battery-out.webp` | 裁到相机+电池区域；1 先取下电池 / 2 按住按钮；页面两系统共用 |
| `MVIMG_20261220_201758.jpg` | `assets/photo-03-button-hold.webp` | 手指按住深刷线红色按钮（900×1200）；两系统共用；箭头指按钮 |
| `Screenshot_2026-12-20-20-18-04-833_com.android.systemui.jpg` | `assets/android-09-9008-usb-permission.webp` | 1200×1260 裁切；QUSB 9008 USB 权限窗，顶部「等待 USB 授权」；SN 尾四位遮住；黄框 1 确定 |
| `Screenshot_2026-12-20-20-18-08-597_com.android.systemui.jpg` | `assets/android-10-9008-usb-open-permission.webp` | 同上，第二张「要打开 Action 5 工作台」；SN 尾四位遮住；黄框 1 确定 |
| `MVIMG_20261220_201927.jpg` | **未使用** | 相机屏显 FactoryMode；当前机制下仅解锁/Root 不会自动显示，要可选工程界面包 + 开关。不要拿它判断 Root；没有放入页面/资产 |

## 前几轮已使用的原片

- `MVIMG_20261220_165641.jpg` → `photo-03-charge-only.webp`（「仅充电」菜单，1200×800）
- 16:57:42 系统截图 → `photo-04-android-permission.webp`（Osmo 普通 USB 权限窗，1060×660，只遮 SN 末尾 FF）
- 16:57:44 系统截图 → `photo-04-android-permission-charging.webp`（顶部「反充中」是正常 + Osmo 权限窗，560×790，只遮 SN 末尾 FF23）
- 16:58:08 工作台截图 → `android-real-extensions.webp`（560×895）
- 用户给的 macOS ADB 冲突窗截图 → `macos-adb-conflict.webp`

## 已删除的旧占位

`photo-01-kit.svg`、`photo-02-deep-flash.svg` 已删除；不再有“还差现场照片/待补”的内容。
