# Action 5 Workbench 0.4.1

外发日期：2026-12-03

## 下载

- `Action5Workbench-0.4.1-2026-12-03-public.apk`
  - SHA-256: `4e29f9c306d57e40b6f27986e8d1c633451a7f57d06a99bd0d32a0d7bb3b5e7b`
- `Action5-Workbench-0.4.1-2026-12-03-macOS.dmg`
  - SHA-256: `7cb60eb2180ec3267a96cb84cce018645996afcf6a1564031fd8ded4f0cd775a`

## 这一版修了什么

### 相机 LUT

- 修复 LUT 菜单显示 `3`、乱码、方框：名称改为文件名，不再使用 `.cube` 的 `TITLE` 字段。
- 修复 LUT Off 后无法重新进入/选中的回退问题。
- photo-enhance 升级到 0.4.4。

### 前屏与 QS

- 修复相机重启后前屏只有 liveview、没有 icon/状态、触摸无响应的问题。
- 同一原因导致的 QS 模式切换语音延迟一并消失。
- 工作台/camera lifecycle 会检查前屏 GUI 是否完成页面挂载；必要时自动重启 `sub_gui`。

### Android 工作台

- 随包能力直接勾选，不再手动导入。
- 无设备时不显示原始 JSON。
- Root/扩展包状态自动刷新；安装/卸载/回退后等待相机重连。
- 9008 序列号、ADB 首次安装、USB 主从/C-to-C 提示改进。
- 诊断导出保存到 `Download/Action5Workbench/`。

### macOS 工作台

- 启动自动导入随包 optional 能力。
- release + capability 两把公钥验签。
- 修复相机重启后包生命周期健康检查的前屏恢复。

## 已验证

- 相机层：LUT 名称/Off/On/浓度、前后屏、QS 语音正常。
- macOS：smoke PASS；真机 camera bootstrap 自动导入 0.4.4；包卸载/重装通过。
- Xiaomi 14 Android：安装、Root 识别、包状态、诊断导出、卸载/重装及自动重连通过。
- 回退在修复前已通过；本版只增加前屏健康恢复，不改变回退算法。

## 安装提示

- Android：允许安装未知来源；首次连接相机时在系统弹窗允许 USB 访问。
- macOS：DMG 未 Developer ID 公证，首次打开如被 Gatekeeper 拦截，请在“系统设置 → 隐私与安全性”中允许。
- 扩展包安装/卸载/回退会重启相机，通常等待 10–60 秒；不要重复点击。

## 已知边界

- `ui-render` 离屏 GUI 捕获默认禁用，尚未作为稳定功能发布。
- a5CLI 仍为 0.4.0；0.4.1 的 CLI 诊断增强未包含在本版。
- EDL 写入有设备风险，userdata 默认不写，请按工作台步骤确认目标序列号。

## 下载镜像（Cloudflare R2）

- APK：https://download.morningcraft.cc/action_enhance/Action5Workbench-0.4.1-2026-12-03-public.apk
- macOS DMG：https://download.morningcraft.cc/action_enhance/Action5-Workbench-0.4.1-2026-12-03-macOS.dmg
- SHA-256 清单：https://download.morningcraft.cc/action_enhance/SHA256SUMS-0.4.1.txt
