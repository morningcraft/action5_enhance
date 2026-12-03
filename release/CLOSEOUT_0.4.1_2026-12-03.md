# 0.4.1 收口结果

日期：2026-12-03  
状态：**Android APK / macOS DMG 已打 0.4.1；macOS smoke + 真机 camera bootstrap 通过；Xiaomi 14 已装 0.4.1 并通过只读相机连接/包状态/诊断导出；包生命周期修复后通过：自动前屏 GUI 健康恢复。**

## 已修

- Android 随包能力直接勾选；
- Root/扩展包状态自动刷新；
- 9008 target serial / 空 serial 拒绝；
- ADB 首次失败提示；
- 安装后重连等待；
- 诊断导出 Downloads / 提示缩短；
- 工作模式视觉；
- C to C 主从提示；
- macOS 随包 optional 自动导入、双公钥；
- photo-enhance 0.4.4：
  - LUT 空 last-style 默认开启；
  - LUT 名按文件名，修复 CUBE TITLE 污染；
- 修复测试中直接改 `active-packages.json` 丢失 0600 导致 Foundation 启动失败。

## 最终产物

```text
Android APK:
dist/android/Action5Workbench-0.4.1-2026-12-03-public.apk
4e29f9c306d57e40b6f27986e8d1c633451a7f57d06a99bd0d32a0d7bb3b5e7b

macOS DMG:
dist/macos/Action5-Workbench-0.4.1-2026-12-03-macOS.dmg
7cb60eb2180ec3267a96cb84cce018645996afcf6a1564031fd8ded4f0cd775a
```

APK 内 bundle：
- Foundation 0.4.2
- a5CLI 0.4.0
- photo-enhance 0.4.4
- devtools-ui 0.4.0

## 已验证

相机层：

- 冷启动后 foundation/watch/gui active；
- 媒体 sda13/mmcblk1p1 挂载；
- photo mode5/eligible/LUT 13-50 applied；
- preview 29.99fps/errors0；
- LUT 名称：大师-兰/竹/梅、兔小呆-蓝漾正确；
- OFF/ON/浓度此前已验证并恢复。

macOS：

- DMG smoke PASS；
- 真机 camera bootstrap：
  ```text
  Bootstrapped photo-enhance 0.4.4
  Bootstrapped devtools-ui 0.4.0
  available includes photo-enhance
  installed photo-enhance 0.4.4
  ```
- 未做 Mac 9008 写入。

Android：

- 单元测试/构建通过；
- 小米 14 已安装 0.4.1，启动、无设备等待态、扩展包门槛页通过；
- 修复无设备时全局消息显示 raw JSON 的问题；
- 无线 ADB 下接 Action 5（手机 USB Host）：显示“相机已 Root”“可以安装扩展包”，读到 Foundation 0.4.2、a5CLI 0.4.0、照片强化 0.4.4、工程界面 0.4.0；
- 导出诊断成功，保存到 `Download/Action5Workbench/`；
- 卸载 devtools-ui：成功；首次重装：成功；回退：成功；
- 旧 APK 最后一次重装 devtools-ui 失败：相机重启后前屏 GUI 启动卡住；`systemctl restart sub_gui` 后前屏恢复，QS 模式语音延迟同时消失；
- camera lifecycle 增加 `front_gui_healthy`/`ensure_front_gui`：前屏未挂载时自动重启 `sub_gui` 并等待 `GUI_PAGE`；
- 新 APK 回归：Xiaomi 14 卸载/重装 devtools-ui 均成功自动重连，四包恢复，无需手动重启前屏；
- 用户现场确认：前屏 icon/触摸和 QS 语音均正常；
- 回退在修复前已通过，修复不改变回退算法；
- 未做 9008 写入。

## 已知未纳入

- `ui-render` 离屏捕获默认禁用；屏幕冻结疑与它有关，不能算已修；
- a5CLI 0.4.1（ui-action/ui-render/动态 capture）源码已改但**未打包**，因为默认包签名密钥不在这台机器；留待下个包更新；
- macOS Developer ID/公证未做；
- 0.5 云包未开始。
