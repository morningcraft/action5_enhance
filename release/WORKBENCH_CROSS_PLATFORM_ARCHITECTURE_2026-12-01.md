# Workbench 跨平台架构：一套前端，Mac + Android 双产品

## 0. 修正之前的方向

之前把 Mac 说成“开发/恢复工具”、Android 说成“简化用户端”是不对的。

目标是：

- **MacBook、Android Pad、Android Phone 都是完整客户端**
- 同一套响应式前端
- 同一套功能语义和状态
- 同时发布 DMG 和 APK
- 开源

## 1. 结论

**一套前端完全可行。**

但不建议强行做成“一套后端二进制”。

正确结构是：

```text
                 ┌────────────────────────────┐
                 │      共享 Web 前端          │
                 │  HTML / CSS / JS / Compose? │
                 │  响应式，无平台业务逻辑       │
                 └─────────────┬──────────────┘
                               │ 同一套 /api 合约
              ┌────────────────┴────────────────┐
              │                                 │
     ┌────────▼────────┐               ┌────────▼────────┐
     │  macOS 后端适配   │               │ Android 后端适配 │
     │ Node + Python    │               │ Kotlin + USB Host│
     │ adb / pyusb      │               │ EDL / ADB 原生   │
     └────────┬─────────┘               └────────┬────────┘
              │                                 │
     ┌────────▼────────┐               ┌────────▼────────┐
     │ Action 5 Pro     │               │ Action 5 Pro     │
     │ macOS USB        │               │ Android USB Host │
     └──────────────────┘               └──────────────────┘
```

**共享的是 UI 和 API 合约；平台 USB 后端必须分开。**

原因是：

- macOS 可以用 adb/pyusb/系统 USB
- Android 没有 adb server，也没有 Python/pyusb 宿
- Android 必须用 UsbManager + 原生 USB Host
- 两边 EDL 协议一样，但系统访问方式不同

## 2. 为什么不把 Node/Python 直接搬进 Android

不推荐：

- 把 Node/Python 运行时塞进 APK
- 依赖 Termux
- 通过无线 ADB 刷机

原因：

- APK 体积和稳定性
- Android USB 权限必须由 App 持有
- 外部 adb/EDL 进程拿不到 App 的 USB 文件描述符
- 后台/前台生命周期不可控

Android 侧应该是：

- Kotlin UI 壳 + WebView/Compose
- Kotlin/C++ USB Host
- 原生 EDL/ADB 实现
- 相机侧 Python 可继续复用（通过 ADB 推上去跑）

## 3. 共享前端怎么设计

当前 `workbench/web/` 已经是一个独立的静态前端，可以继续用。

### 3.1 API 合约

所有平台统一接口：

- `GET /api/state`
- `GET /api/prepare`
- `GET /api/prepare/usb-state`
- `POST /api/prepare/identify`
- `POST /api/prepare/unlock`
- `POST /api/prepare/verify-boot`
- `POST /api/prepare/restore`
- `POST /api/prepare/repair`
- `POST /api/prepare/reset`
- `POST /api/plan`
- `POST /api/apply`
- `POST /api/import`
- `POST /api/import-bundled`
- `POST /api/engineering`
- `POST /api/shutdown`

统一：

- JSON 请求/响应
- 同一套错误码
- 同一套 capability 字段
- 同一套 session token
- 同一套进度/回执结构

### 3.2 平台能力

后端返回：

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

前端按 capability 显示/隐藏，而不是写死平台判断。

### 3.3 平台差异隔离

前端只负责：

- 页面
- 状态机展示
- 表单
- 进度
- 诊断折叠
- 错误人话

平台适配层只负责：

- USB 枚举
- EDL/ADB 操作
- 文件选择
- 下载/分享
- 启动/退出应用
- 系统权限

## 4. Android App 的完整功能

Android 不是简化版，至少应包含：

- 设备识别
- 普通 USB / 9008 / 900E 状态
- EDL 备份
- D1 生成
- ABL 写入
- Root 启动验收
- 扩展包导入
- 安装/卸载/回退
- 扩展设置
- 诊断导出
- 安全退出

与 Mac 共用同一套前端和业务文案。

## 5. 两种后端策略

### 方案 1：共享前端 + 双后端

- macOS：Node + Python（现有）
- Android：Kotlin + 原生 USB
- 优点：
  - 前端快速统一
  - Mac 现有代码可保留
  - Android 从 PoC 开始
- 缺点：
  - EDL/ADB/包事务逻辑要在 Kotlin 再实现一遍
  - 两边需要同样测试矩阵

**适合先做产品闭环，成本最低。**

### 方案 2：共享前端 + Rust 核心

- 前端不变
- EDL/ADB/包事务用 Rust
- macOS/Android 通过 JNI/FFI
- 优点：
  - 一套核心逻辑
  - 长期维护更好
- 缺点：
  - Rust USB/EDL/ADB 迁移成本大
  - Android USB 文件描述符桥接复杂
  - 现有 Python 验证不能直接复用

**适合后期统一核心，不建议一开始就做。**

### 推荐

先做 **方案 1**：

1. 抽出 API 合约
2. 前端平台无关化
3. Mac 保持现有后端
4. Android 做只读 EDL PoC
5. Android 再补 ADB/包安装
6. 后续评估 Rust 核心

## 6. 打包与发布

### 共享前端产物

```text
web-dist/
  index.html
  app.js
  style.css
  assets...
```

DMG 和 APK 都打包同一个 `web-dist`，用 hash 绑定版本。

### macOS DMG

- `Action 5 Workbench.app`
- WKWebView
- 内置 Node/Python/adb/libusb
- App 启动 → 启动本地 server → 加载 `web-dist`
- App 退出 → `/api/shutdown` → SIGTERM
- Developer ID 签名、公证

### Android APK

- `Action5Workbench.apk`
- WebView 壳 + Kotlin 本地 API + USB Host
- 可内置同一 `web-dist`
- 前台服务保持 USB 访问
- APK 签名
- GitHub/F-Droid 分发

### 开源

- 共享前端
- macOS 后端
- Android 后端
- 构建脚本
- 许可/风险说明
- 不包含厂商镜像或作者 ABL

## 7. 响应式设计要求

同一套页面需要覆盖：

- MacBook 13–16 寸
- Android Pad 8–12 寸
- Android Phone 6–7 寸
- 横屏/竖屏
- 触控 + 鼠标
- 软键盘
- 安全区
- 文件选择
- 下载/分享
- 无 hover 依赖
- 44px 触控目标

当前页面已经具备响应式基础，后续要补：

- Android WebView 真机测试
- 触控操作
- 安全区
- 文件导入/下载
- 横屏布局

## 8. 开发路线

### 阶段 A：前端平台无关化

- 抽出 API 合约
- 前端支持 capability
- 统一 loading/错误/进度
- 让 Mac 和 Android 都能接

### 阶段 B：macOS DMG

- App 壳
- 内置运行时
- 启动/退出/签名

### 阶段 C：Android EDL PoC

- Kotlin + USB Host
- 识别 9008
- 读 GPT
- 只读备份

### 阶段 D：Android 写入

- D1/ABL
- reset
- Root 验收

### 阶段 E：Android ADB + 包

- ADB transport
- 包导入/安装/回退
- 设置

### 阶段 F：双端发布

- DMG + APK
- 同一版本号
- 同一前端 hash
- 开源 release

## 9. 结论

- **一套响应式前端：完全可行，也是正确方向。**
- **一套后端二进制：不现实。**
- 建议采用 **共享前端 + API 合约 + macOS/Android 双后端**。
- Mac 和 Android 都应是完整产品，功能对齐，不是开发机/简化版关系。
- 先抽 API/前端平台无关化，再做 Android EDL PoC 和 macOS DMG 壳。


## 10. 实施计划

具体工作包、API 合约、功能对齐矩阵、门禁和估算见：

[WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md](WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md)

## 11. 当前顺序

1. 先补实验机回滚/原厂恢复/二次 Root 验收
2. CP0 共用 API/前端平台无关化
3. CP1 macOS DMG 壳
4. CP2–CP5 Android 壳/EDL/ADB
5. CP6 双端发布

实验机验收步骤见 [WORKBENCH_EXPERIMENT_ACCEPTANCE_PLAN_2026-12-01.md](WORKBENCH_EXPERIMENT_ACCEPTANCE_PLAN_2026-12-01.md)。
