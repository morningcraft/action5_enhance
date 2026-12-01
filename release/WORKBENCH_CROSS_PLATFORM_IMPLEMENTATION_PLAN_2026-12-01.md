# Workbench 跨平台实施计划（macOS + Android，一套前端）

日期：2026-12-01  
状态：计划，未开始平台代码  
适用范围：`action5_enhance/workbench` 及后续 Android App  
关联：[跨平台架构](WORKBENCH_CROSS_PLATFORM_ARCHITECTURE_2026-12-01.md) · [Android 评估](WORKBENCH_ANDROID_APP_ASSESSMENT_2026-12-01.md) · [DMG 方案](WORKBENCH_DMG_PACKAGING_2026-12-01.md)

## 0. 目标

一套响应式前端，同时服务：

- macOS（DMG）
- Android Phone（APK）
- Android Pad（APK，同一 APK 自适应）
- 开源

Mac 和 Android 都是完整产品，功能语义一致；平台差异只在 USB/系统适配层。

**不做：**

- 不把 Node/Python 塞进 APK
- 不强行一套后端二进制
- 不做一个只能在浏览器打开的纯 Web 产品

## 1. 总体架构

```text
                    shared web-dist
          index.html / app.js / style.css
                响应式 + capability 驱动
                          │
                   shared /api contract
             ┌────────────┴────────────┐
             │                         │
    macOS adapter                  Android adapter
    Node + Python                  Kotlin + USB Host
    adb / pyusb / EDL              native EDL / ADB
             │                         │
       macOS USB                  Android USB Host
             │                         │
                Action 5 Pro
```

### 1.1 前端

共享：

- `workbench/web/` 现有静态前端
- 响应式布局
- 状态机展示
- 安装进度/重启等待
- 错误人话/诊断折叠
- 导入/设置/导出

前端只依赖 API 合约和 capability，不直接判断平台。

### 1.2 macOS 适配

- 保留现有 Node local-server + Python bridge
- 新增 DMG App 壳：WKWebView + App 生命周期
- 内置 Node/Python/adb/libusb
- 启动/退出由 App 管理

### 1.3 Android 适配

- Kotlin App + WebView（或 Compose 壳 + WebView）
- Kotlin 本地 HTTP server 提供同一 `/api`
- Android USB Host：
  - 普通 USB / 9008 / 900E 枚举
  - Sahara / Firehose
  - EDL 备份/写入
- ADB transport 与包安装
- 相机侧 Python 可继续通过 ADB 推送执行

## 2. 共享 API 合约

必须版本化，建议 `contract_version: 1`。

### 2.1 设备/准备

```text
GET  /api/state
GET  /api/prepare
GET  /api/prepare/usb-state
POST /api/prepare/identify
POST /api/prepare/unlock
POST /api/prepare/verify-boot
POST /api/prepare/restore
POST /api/prepare/repair
POST /api/prepare/reset
```

### 2.2 能力包

```text
POST /api/plan
POST /api/apply
POST /api/import
POST /api/import-bundled
POST /api/engineering
```

### 2.3 应用

```text
POST /api/shutdown
```

### 2.4 响应约定

- 同一个状态 JSON
- 同一个错误 JSON
- 同一个进度/回执结构
- 同一个 session token 头
- capability：

```json
{
  "platform": "macos",
  "capabilities": {
    "edl": true,
    "adb": true,
    "packageImport": true,
    "packageInstall": true,
    "nativeExtension": false,
    "shutdown": true
  }
}
```

## 3. 工作包

### CP0 · 共享前端平台无关化

**目标**：让现在这套 UI 可以在 Mac 和 Android 两个壳里运行。

- 抽出正式 API 合约
- 前端根据 `capabilities` 显示/隐藏
- 移除 Node 特定路径/implicit 行为
- 统一操作进度/错误/诊断
- 增加 Android WebView 所需的文件导入/下载回退
- 产出 `web-dist/` 与 hash

**验收**：

- 现有五套浏览器回归通过
- 同一前端在模拟 Mac API 和模拟 Android API 下都能跑
- 平台差异只通过 capability 出现

### CP1 · macOS DMG

- App 壳：WKWebView + menu + lifecycle
- 打包 Node/Python/adb/libusb
- App 启动本地 server
- 退出调用 `/api/shutdown` + SIGTERM
- App 签名、DMG 构建

**验收**：

- 不依赖 Terminal
- 双击可启动
- 退出后无残留 Node
- 与 Web 版 API 一致

### CP2 · Android 壳 + USB Host

- Kotlin App + WebView + 本地 HTTP
- USB 权限/枚举
- 设备状态：普通 USB / 9008 / 900E / ADB
- 前台服务和屏幕常亮
- 本地文件导入

**验收**：

- Android 手机能识别 Action 的普通 USB/9008
- 页面能显示同一套状态
- 不需要 Root 手机

### CP3 · Android EDL 只读 PoC

- Sahara
- Firehose
- GPT 读取
- ABL/devinfo 只读备份
- 备份导出

**验收**：

- 只读进 Firehose
- 能 `printgpt`
- 能备份且 hash 可校验
- 不写任何分区

### CP4 · Android EDL 写入/root

- D1 devinfo
- ABL 两槽
- 回读校验
- reset
- Root/cmdline/服务验收

**验收**：

- stock → root
- Root 后启动验收
- 失败可回滚 stock
- 与 Mac 同一份前端交互

### CP5 · Android ADB + 能力包

- ADB transport
- Root ADB 连接
- 包导入/安装/卸载/回退
- 重启等待/reconnect
- 设置/诊断/退出

**验收**：

- 与 Mac 功能对齐
- 安装进度和重启等待可见
- 包状态可恢复
- 不依赖手机 Root

### CP6 · 双端发布

- 同一 `web-dist` hash
- 同一版本号
- DMG + APK
- 开源 release
- 许可/风险/第三方声明

**验收**：

- Mac/Android 都能完成同一主流程
- 无厂商镜像/未授权 ABL
- 发布包可复现

## 4. 功能对齐矩阵

| 功能 | macOS | Android | 备注 |
|---|---|---|---|
| 设备识别 | ✅ | ✅ | USB 适配不同 |
| 9008/EDL | ✅ | ✅ | Android 原生 |
| 备份/恢复 | ✅ | ✅ | 同一前端 |
| Root | ✅ | ✅ | 同一协议 |
| 能力包导入 | ✅ | ✅ | SAF/文件选择 |
| 安装/卸载/回退 | ✅ | ✅ | Android 走 ADB |
| 工程设置 | ✅ | ✅ | 同一 API |
| 诊断导出 | ✅ | ✅ | 平台分享 |
| 退出应用 | ✅ | ✅ | App 壳 |

## 5. 开发顺序与门禁

```text
实验机安全验收
  → CP0 API/前端
  → CP1 macOS DMG
  → CP2 Android 壳 + USB 状态
  → CP3 Android EDL 只读 PoC
  → CP4 Android EDL 写入
  → CP5 Android ADB/包
  → CP6 双端发布
```

硬门禁：

- 实验机回滚/二次 Root 未过，不上日用机
- Android 只读 EDL 未过，不写分区
- CP0 未过，不开始双端 UI 验收
- Mac 和 Android 不共享未经测试的物理写入路径

## 6. 风险

1. Android USB Host 机型兼容/OTG 供电
2. Android EDL 实现和错误恢复
3. Android ADB transport 复杂度
4. 两套后端行为漂移
5. APK 分发/合规/第三方许可
6. WebView 文件导入/下载差异

缓解：

- 先只读 PoC
- 同一 API schema + contract tests
- 真机矩阵
- 失败保留回执，不重复写
- 文档明确支持范围

## 7. 估算

| 工作包 | 估算 |
|---|---|
| CP0 API/前端 | 3–5 天 |
| CP1 macOS DMG | 3–5 天 |
| CP2 Android 壳/USB | 1 周 |
| CP3 Android EDL 只读 | 1–2 周 |
| CP4 Android 写入/root | 1–2 周 |
| CP5 Android ADB/包 | 1–2 周 |
| CP6 双端发布 | 1 周 |

粗略：CP0–CP1 约 1–2 周；Android PoC 约 2–4 周；完整双端约 1.5–2.5 个月（单人，含真机）。

## 8. 当前状态（2026-12-01 更新）

- CP0 已完成：`workbench/contract.json` v1（13 capability / 20 路由）、`GET /api/capabilities`、`POST /api/diagnostics`、`--platform/--web-dist`、前端 capability gating、`dist/web-dist` 与确定性 hash；主/EDL/Root/Session/Native/Direct 浏览器套件通过。见 [合约 v1 说明](WORKBENCH_CONTRACT_V1_2026-12-01.md)。
- CP1 macOS App 壳已实现：AppKit+WKWebView、内置 Node 22.22.0/Python 3.12.16/adb、启动本地 server、退出 `/api/shutdown` + SIGTERM/SIGKILL；`workbench/macos/smoke-test.mjs` 58 项断言通过，`.app`/DMG 已构建（ad-hoc 签名、未公证）。见 [CP1 说明](WORKBENCH_DMG_CP1_2026-12-01.md)。
- CP2 Android 壳已实现：Kotlin WebView + 本地 loopback HTTP + USB Host 枚举，32 项 JVM 测试通过，APK 已安装到 Xiaomi 14 并验证 `/api` 与页面渲染；Android 当前只开放设备连接状态（`edl/adb/packageInstall=false`）。见 [CP2 说明](WORKBENCH_ANDROID_CP2_2026-12-01.md)。
- CP2 真机项已补：无线 ADB 下相机普通 USB（2CA3:0025）与 9008（05C6:9008）均被 Android 识别，`USB_DEVICE_ATTACHED` 自动拉起；手机端进入 9008 比 PC 慢（约 30s），页面已提示按住深刷线按钮直到显示“9008/EDL 已连接”。900E 未测。
- CP3 已完成并真机验收：Android 原生 Sahara 直传 + Firehose configure + 6 LUN GPT + devinfo/abl_a/abl_b 两次读取与 SHA-256，保存到手机；`POST /api/edl/read` 返回 200（约 2.6s），ABL/devinfo hash 与已知 stock 完全一致，reset=true，未写任何分区。见 [CP3 说明](WORKBENCH_ANDROID_CP3_2026-12-01.md)。
- CP4 已完成并真机验收：Android 写入 D1 devinfo + 候选 ABL 两槽，空写自检、回读校验、reset；写入后 Mac ADB 验证 `uid=0(root)`、cmdline engineering、三服务 active、分区 hash 与回执一致。实验机现已 Root；userdata 未写。见 [CP4 说明](WORKBENCH_ANDROID_CP4_2026-12-01.md)。
- CP5A 离线完成（Android USB Host ADB client + `/api/adb/verify` + `adb=true`，154 项 JVM 测试）；真机已识别 ADB 接口和 `adb-ready`，但 CNXN 握手未通，Root 验证目前由 Mac ADB 完成。CP5A 真机未通过；CP5B（包导入/安装/卸载/回退）未开始。见 [CP5 说明](WORKBENCH_ANDROID_CP5_2026-12-01.md)。
- 实验机核心 stock→root 已通过；会话回滚/原厂恢复已真机验收并回到 stock；恢复出厂后 debugmode 已消失。
- 实验机 `0799FF23` 当前为原厂基线，保留给 Android EDL 只读 PoC（CP3）；日用机未动。
