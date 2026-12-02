# 0.4.1 收口结果

日期：2026-12-03  
状态：**Android APK / macOS DMG 已打 0.4.1；macOS smoke + 真机 camera bootstrap 通过；Android 真机待明天。**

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
3548c741a57121c425f060468c95dc227245df9a1320f6a610e7db19a3cb1c39

macOS DMG:
dist/macos/Action5-Workbench-0.4.1-2026-12-03-macOS.dmg
05b62611f062f15d83a63e9718250ef8dfe8fab71fba8702b4c60c78b7ca19c7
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
- 小米 14 真机待明天。

## 已知未纳入

- `ui-render` 离屏捕获默认禁用；屏幕冻结疑与它有关，不能算已修；
- a5CLI 0.4.1（ui-action/ui-render/动态 capture）源码已改但**未打包**，因为默认包签名密钥不在这台机器；留待下个包更新；
- macOS Developer ID/公证未做；
- 0.5 云包未开始。
