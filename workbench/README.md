# Action 5 工作台 · 0.4 技术预览

本目录是面向已 Root Action 5 Pro 的技术预览工作台；不是应用框架/第三方组件平台。

- 公开入口：`Start-Menu.command`（离线/相机选择）、`Start-Camera.command`、`Start-Offline.command`
- 能力包：默认使用 `dist/workbench-acceptance` 的 0.4 四包
- 设备准备：页面内“设备准备”使用 `foundation/prep`；四件材料由用户自备，真实 9008 写入仍需单独验收
- 真机已验证：0.4 四包安装、照片包卸载/重装/回退（同 boot），媒体/LUT/设置保留；冷重启和真实 EDL 待现场验收
- 支持范围：[SUPPORT_MATRIX.md](SUPPORT_MATRIX.md)
- 诊断：页面“导出诊断”生成本地 JSON，不自动上传

源码模式需要本机 Node.js 22、Python 3.10+、adb；从已签名候选解包的用户使用候选内的启动器。当前不包含 target-test/Phase B 的公开入口；这些代码只保留给测试线。
