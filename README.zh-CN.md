**简体中文** | [English](README.md)

# Action 5 Workbench

面向 **DJI Osmo Action 5 Pro** 的跨平台本地维护工具，用于扩展能力包、照片/视频增强、设备准备和恢复。

> 这是独立的非官方项目，与 DJI 没有隶属、授权或支持关系。使用风险由使用者自行承担。

## 这是什么

本仓库包含：

| 组件 | 用途 |
|---|---|
| `workbench/` | 共享响应式 Web UI + `/api` 合约，以及 macOS 宿主和 Android App |
| `foundation/` | 相机侧运行时、EDL 准备/恢复、能力包生命周期 |
| `capabilities/` | 能力包：Foundation、a5CLI、photo-enhance、devtools-ui |
| `knowledge/` | 架构、安全、管线参考笔记 |
| `examples/` | 小型能力包示例 |

macOS 与 Android 共用同一套前端和合约。macOS 宿主使用 Node.js + Python；Android 宿主使用 Kotlin、WebView 和 Android USB Host。能力包会安装到相机并以 root 权限运行，因此只应安装你信任的包。

## 支持范围

- 相机：DJI Osmo Action 5 Pro，profile `qcs8550_ac204`，固件基线 `ac204-b4deabe-5.15.123-ab602`。
- macOS：Apple Silicon，macOS 13 或更高版本。
- Android：Android 8.0（API 26）或更高版本，需要 USB Host/OTG。

本快照不支持其他固件、机型或区域。EDL/解锁路径是可选的，需要自备 Firehose loader 和深刷线；参见 `BUILDING.md` 与 `SECURITY.md`。

## 构建与测试

参见 [BUILDING.md](BUILDING.md)。快速检查：

```sh
PYTHONPATH=tests python3 -m unittest discover -s tests -p 'test_prep*.py'
node --test tests/workbench_prep_http.test.mjs tests/workbench_prep_process.test.mjs
node workbench/build-web-dist.mjs
node tests/test_contract.mjs
node tests/test_web_dist.mjs
```

## 仓库结构

```text
workbench/       UI、合约、macOS/Android 宿主实现
foundation/      相机侧运行时与准备/恢复逻辑
capabilities/    能力包源码
knowledge/       架构、安全、管线参考
examples/        能力包示例
tests/          单元、浏览器和集成测试
```

## 安全

- 能力包在相机上以 root 权限执行。
- EDL/解锁/恢复如果中断，可能让相机无法启动。
- 请保留 stock 备份；不要在无法恢复的相机上使用。
- 不要提交厂商固件、Firehose loader、ABL 镜像、用户数据或签名私钥。

安装能力包或使用 EDL 前，请先阅读 [SECURITY.md](SECURITY.md) 和 [knowledge/SAFETY.md](knowledge/SAFETY.md)。

## 许可证

项目代码采用 **GPL-3.0-or-later**；文档和图表采用 **CC BY-SA 4.0**。参见 `LICENSE`、`LICENSES/`、`NOTICE.md` 和 `THIRD_PARTY.md`。
