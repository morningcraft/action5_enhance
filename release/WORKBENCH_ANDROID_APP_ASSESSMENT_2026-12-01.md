> **2026-12-01 16:10 修正**：本文早期把 Mac 写成开发/恢复工具、Android 写成简化用户端，方向不对。  
> 两者都应是完整客户端，共享一套响应式前端和 API 合约。最新架构见  
 > [WORKBENCH_CROSS_PLATFORM_ARCHITECTURE_2026-12-01.md](WORKBENCH_CROSS_PLATFORM_ARCHITECTURE_2026-12-01.md)。  
> 实施工作包见 [WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md](WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md)。

# Action 5 Workbench 迁移 Android App 可行性评估

## 1. 当前后端到底在做什么

当前不是“一个网页 + 云服务”，而是**本机 Node Web 服务 + Python 设备桥 + USB 工具链**：

```text
浏览器
  → workbench/local-server.mjs（127.0.0.1 随机端口）
  → Python bridge
  → adb / pyusb(EDL) / 相机上的 Python
  → Action 5 Pro
```

### Node 层

`workbench/local-server.mjs`：

- 提供页面和 API
- 随机 loopback 端口
- 每个会话一个 token，API 校验 `x-a5-session`
- 管理安装计划、回执、session、日志、shutdown
- 启动 Python bridge 子进程

### EDL / 刷机层

`foundation/prep/`：

- `usb_devices.py`：识别普通 USB / 9008 / 900E / ADB
- `edl.py`：Sahara + Firehose
  - 上传 Firehose loader
  - 读取 GPT
  - 备份 ABL / devinfo
  - 生成 D1 devinfo
  - 写 ABL 两槽、devinfo
  - reset
- `boot.py`：启动后检查 root/cmdline/服务
- `bridge.py`：编排一次准备会话

EDL 依赖 Python + pyusb/libusb；macOS 上还要处理 usbmuxd/ptpcamerad 抢占。

### 能力包安装层

`workbench/package_bridge.py` + `workbench/device_host.py`：

- 通过 ADB 连接 Root 相机
- 校验 space/inode
- 推文件到相机
- 相机侧执行 Python 脚本：
  - `workbench_device.py`
  - `file_transaction.py`
  - `storage_gate.py`
- 事务安装/回退/卸载
- 通过 systemd/journal 处理重启、失败恢复
- 安装后相机重启，主机轮询 ADB 重连

### 当前后端的关键限制

- `DeviceHost.transport()` 依赖 **macOS ioreg + adb devices**
- EDL 依赖 **pyusb/libusb**
- 包安装依赖 **外部 adb 命令 + 相机侧 Python**
- UI 是 Node 静态服务
- 启动/停止依赖 Terminal / `.command` 脚本

## 2. Android App 是否适合

**结论：方向非常适合，但不能直接把 Node/Python 搬过去；需要做 Android 原生 USB Host 客户端。**

### 适合的地方

1. **用户场景更自然**
   - 手机直接通过 USB-C/OTG 连 Action
   - 不需要 Mac / Windows / Terminal
   - 外出也能备份、解锁、安装扩展
2. **USB Host API 可用**
   - Android `UsbManager` 可以枚举 9008/普通 USB
   - 可以直接拿到 bulk/control 端点
   - 可以在 App 内请求 USB 权限
3. **9008 场景适合手机**
   - 相机本身有电池，不需要手机供电大电流
   - 手机 USB Host 可以完成 9008 枚举
   - 深刷线/按电池流程可以在 App 内分步引导
4. **Root 后的扩展包场景适合手机**
   - 手机直接 USB 连接，页面内选包、安装、重启、等待重连
   - 不需要电脑
5. **离线、隐私**
   - 全部本地 USB；不需要云
   - 包签名和材料 SHA 可以本地校验

### 不适合直接照搬的地方

1. **Node + Python 不能直接作为 Android 后端**
   - Android App 里跑 Node/Python 会引入大运行时、权限和稳定性问题
   - Termux 只适合极客，不适合普通用户
2. **EDL 协议要重写**
   - 当前 `edl.py` 是 Python + pyusb
   - Android 需要 Kotlin/C++ + USB Host/libusb 实现 Sahara/Firehose
   - 这是最大开发量
3. **ADB 协议要解决**
   - 不能依赖 Mac 上的 adb server
   - Android 手机需要自己实现 ADB transport（CNXN/AUTH/OPEN/WRTE/CLSE）或用可靠 libusb 方案
   - 包安装、推文件、shell 都要走它
4. **USB Host 兼容性**
   - 不是所有 Android 机的 USB-C 都支持 Host/OTG
   - 部分机型需要 OTG 转接头/带供电 Hub
   - 需要实际测试 9008 枚举和长时间写入稳定性
5. **分发与合规**
   - Google Play 对刷机/root 工具政策不友好
   - 更现实是 GitHub/F-Droid/官网 APK 侧载
   - 不能内置厂商镜像、作者 ABL、未授权闭源库

## 3. 能复用什么

### 可以直接复用（逻辑/协议）

- GPT 分区布局读取逻辑
- D1 devinfo 两字节规则
- 候选 ABL 选择策略
- ABL 两槽写入和回读策略
- 设备状态机：普通 USB / 9008 / 900E / ADB Root
- 包生命周期/事务/存储门槛
- 相机侧 Python 脚本（通过 ADB 推上去执行）
- 回执、session、回滚设计

### 需要重写（平台层）

- Node local server + 浏览器 UI → Kotlin/Compose 原生 UI
- Python pyusb EDL host → Kotlin/C++ USB Host
- macOS ioreg/ADB → Android UsbManager + ADB client
- `.command` 启动/关闭 → Android Activity/Foreground Service
- 文件选择/导入 → Android SAF
- 日志/诊断导出 → Android share/SAF

## 4. 推荐技术方案

### 方案 A（推荐）：原生 Kotlin App + 少量 C++/libusb

- UI：Kotlin + Jetpack Compose
- USB Host：Kotlin `UsbManager`/`UsbDeviceConnection`
- EDL：JNI + libusb 或 Kotlin bulk transfer 实现 Sahara/Firehose
- ADB：Kotlin 实现 ADB transport
- 包安装：ADB shell + push，复用相机侧 Python
- 本地文件：SAF
- 后台：Foreground Service + 屏幕常亮
- 无网络权限

### 方案 B：Kotlin UI + Rust 核心

- Rust 负责 EDL/ADB/USB 协议
- 通过 JNI/UniFFI 接 Compose
- 对复杂 USB 协议更稳
- 初期成本更高，但长期维护好

### 不推荐

- 把 Node/Python 打包进 APK
- 依赖 Termux
- 通过无线 ADB 刷机
- 直接移植当前 Python 后端

## 5. 分阶段路线

### 阶段 1：只读 EDL PoC

- Android 手机连 Action
- 识别 9008
- 上传 loader
- `printgpt`
- 只读备份 ABL/devinfo 到手机
- 不写入
- 验证 USB Host 稳定性

**目的：先证明手机能稳定进 Firehose。**

### 阶段 2：EDL 写入

- 写 D1 devinfo
- 写候选 ABL 两槽
- 回读校验
- 重启
- Root 状态检查

### 阶段 3：ADB 与能力包

- 实现/接入 ADB
- Root 状态检测
- 包导入、选包、安装/卸载/回退
- 重启等待与重连
- 包设置

### 阶段 4：产品化

- APK 签名
- F-Droid/GitHub 发布
- 风险说明、材料校验、备份导出
- 不支持设备拒绝
- 错误恢复和诊断

## 6. 粗略工作量

| 模块 | 估算 |
|---|---|
| USB Host/设备识别 | 3–5 天 |
| EDL Sahara/Firehose + loader | 1–2 周 |
| 分区备份/写/回读 | 3–5 天 |
| 9008 状态机/用户引导 | 3–5 天 |
| ADB transport | 1–2 周 |
| 包安装/回退复用 | 1 周 |
| Compose UI/导入/设置 | 1–2 周 |
| 真机矩阵/恢复 | 1–2 周 |

**PoC：约 2–3 周；可给普通用户的首版：约 1.5–2 个月（单人、含测试）。**

## 7. 关键风险

1. **EDL 写入失败**
   - 需要断电/拔电池、Sahara error 恢复
   - 手机端必须保留备份和恢复路径
2. **USB Host 兼容性**
   - 机型差异、OTG 供电、连接稳定性
   - 需要明确支持机型/线材
3. **ADB 实现复杂度**
   - 不能假设手机上有 adb server
4. **法律/分发**
   - 固件、ABL、闭源库不可随 APK 分发
   - root/刷机工具不能上 Google Play 主渠道
5. **安全**
   - 不能静默写机
   - 必须确认 SN、展示风险、备份优先

## 8. 结论

**Android App 是值得做的产品方向，尤其是面向普通用户的 9008 解锁/备份/扩展包场景。**

但它不是“把现有 Workbench 套一层壳”，而是一个**新的原生 USB Host 客户端**：

- 可以复用现有协议、状态机、D1/ABL 规则、相机侧 Python
- 必须重写 Node UI、Python EDL host、macOS ADB/ioreg、启动生命周期
- 最大风险是 EDL/ADB USB 协议和机型兼容性
- 建议先做“只读 EDL PoC”，再写分区，最后做 ADB/扩展包

当前 Mac Workbench 应保留作为恢复/开发工具；Android App 作为用户端产品更合适。
