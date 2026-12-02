# 0.4.1 收口清单

日期：2026-12-02  
状态：**代码/测试产物已齐，等待日用机“拔 USB + 电源键正常唤醒”预览对照；未合 main、未发布。**

## 已修

- Android 随包能力直接勾选，不再要求“导入随包能力”；
- Root/扩展包状态切换自动刷新，gate 不再同时显示“已 Root / 未 Root”；
- 9008 写入保留 target serial，空 serial 拒绝；
- ADB 首次写入失败给出明确重连提示；
- 安装后等待以 ADB 链恢复为准，不再死等 120 秒；
- 诊断导出到 `Download/Action5Workbench/diagnostics`，提示缩短；
- 工作模式切换视觉强化；
- C to C 主从反接提示（Android）；
- macOS 启动自动导入随包 optional，补两把公钥；
- photo-enhance 0.4.4：LUT 空 last-style 选首个可见项、LUT 名按文件名（避免 CUBE TITLE 污染）；
- macOS 测试 DMG 已带新 web + 0.4.4。

## 测试产物

```text
Android APK:
dist/android/Action5Workbench-0.4.1-test.20261202-2026-12-02-public.apk
87275801cdeeaa7f2dc2151f0f343a8b02c75a6dc4329fdc8cfe26cf0f7ccaa6

macOS DMG:
dist/macos/Action5-Workbench-0.4.1-test-2026-12-02-macOS.dmg
2a9584c98856f216f10cfb65d9e5ac28244e6111041c54e4519e51c2c0e38670

photo-enhance 0.4.4:
94de01138c89b5709e925547d1d427cc2f900fc99ae0cdd61f659cf4bb8b9bdb
```

这些仍标注 test；正式 0.4.1 需要 bump `versionName/versionCode` 后重打。

## 待确认

1. 日用机拔 USB、按一次电源键正常唤醒后，预览是否恢复；
2. 若恢复：补 0.4.1 版本号、重打正式候选、跑双端冒烟，再合并 main；
3. 若不恢复：先查 camera/QMMF resume/liveview stream-on，不在预览死状态下发 0.4.1。

## 不包含

- 0.5 云能力包网络/UI（已在独立分支，不混入 0.4.1）；
- macOS Developer ID/公证；
- Mac 9008 写入真机验收；
- 个人主页（独立交接文件）。

## 新增：测试工具误判

`c5_screen_capture` 硬编码 DRM plane 158/155；GUI 重启后实际活动 plane 变为 139/136，工具会把黑层当成功返回，`actual_brightness=0` 也不能当屏幕亮灭依据。该问题属于 a5CLI/diagnostic 工具，不改变相机 UI/预览结论；0.4.1 需要修 capture 的动态 plane/元数据输出，避免后续验收再误判。
