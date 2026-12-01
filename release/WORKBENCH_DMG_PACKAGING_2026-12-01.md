# Action 5 Workbench 后端运行与 DMG 打包方案（2026-12-01）

## 1. 当前源码版怎么运行

当前不是一个后台常驻服务，而是一个**本机临时 Web 服务**：

```text
Start-Menu.command
  → Start-Offline.command（模拟设备）
  → Start-Camera.command（真实相机）

Start-Camera.command
  → 读取八位相机标识
  → 启动 Node workbench/local-server.mjs
  → 服务只监听 127.0.0.1 的随机端口
  → 自动 open 浏览器
  → shell 等待 Node 子进程
```

页面不是纯前端：Node 服务同时负责：

- 提供页面、静态资源和 API
- 管理一次性 session token，校验 loopback token
- 调用 Python bridge
- 调 adb / fastboot / EDL 工具
- 管理刷机会话、包安装、日志和回执

真实设备操作链路：

```text
浏览器
  → 127.0.0.1 本地 Node API
  → Python foundation/prep 或 workbench/package_bridge.py
  → adb / fastboot / pyusb(EDL)
  → Action 5 Pro
```

不上传云端；没有常驻后台守护进程。

## 2. 当前怎么关闭

三种方式：

1. 浏览器底部“退出工作台”：调用本地 `POST /api/shutdown`，服务关闭
2. 关闭 Terminal 窗口或按 Ctrl+C：启动脚本的 trap 会 kill Node 子进程
3. 直接退出启动脚本所在终端

关闭服务只停止主机侧工作台，不会回滚相机上已经完成的安装或刷机。

## 3. DMG 开源版建议

### 3.1 用户看到的东西

```text
Action 5 Workbench.app
README.txt
LICENSES/
SHA256SUMS
```

用户双击 `.app`，不需要 Terminal，也不需要预装 Node/Python。

### 3.2 推荐架构

**App 外壳 + 内置运行时 + 本地 WebView**

- 原生 macOS App（SwiftUI 或 AppKit）
- 内置 Node runtime 和 `workbench/local-server.mjs`
- 内置 Python runtime 与所需依赖（或把 Python bridge 改写成随 app 分发的独立二进制）
- 内置 adb / fastboot；EDL 所需 libusb/pyusb 放在 app 私有目录
- App 启动时：
  1. 选择随机 loopback 端口
  2. 启动 server 子进程
  3. 解析 stdout 的 `http://127.0.0.1:<port>/`
  4. 在 WKWebView 打开
- App 退出时：
  1. 先调用 `/api/shutdown`
  2. 再 SIGTERM server
  3. 等待退出，超时 SIGKILL
  4. 清理临时目录

不建议让用户直接访问一个独立浏览器里的 localhost：DMG 版用 `WKWebView` 更容易把 server 生命周期和 app 生命周期绑定，也能避免用户误以为服务会常驻。

### 3.3 DMG 不应包含的东西

- 不应内置作者 ABL、作者 devinfo、厂商受版权保护的分区镜像
- 不应内置未授权的 DJI 二进制/闭源算法
- 不应内置其他人的 userdata
- 可选扩展包：只放允许再分发的已签名 `.tar.gz`；其余让用户自己导入
- 用户自备工程材料由用户放入 Images 目录，并在页面校验 SHA-256

### 3.4 签名与发布

- Developer ID Application 签名
- Hardened Runtime；只申请必要权限
- notarization + stapling
- DMG 本身签名
- 发布 SHA-256 与 release notes
- 首次启动显示非官方/风险说明
- 不把 EDL/root 能力说成官方支持

### 3.5 启动参数

DMG 版不要求用户输入八位相机 ID。App 可以：

- 自动扫描 USB 产品名
- 如果只有一台 Action 5 Pro，直接用它的八位 ID
- 多台时让用户在 App 内选择
- 普通 USB 只读状态；9008 显示 SN 并确认

八位 ID 是网页开发版的启动参数；正式 App 应把它变成内部发现逻辑。

### 3.6 关闭/崩溃处理

- 正常退出：App 终止 server；页面显示“已退出”
- App 崩溃：系统回收子进程；下次启动重新建临时状态
- 相机端安装/刷机中断：保留回执和 session，不重复写
- 页面刷新：只恢复只读状态；写入操作需要重新确认

## 4. 当前需要补的实现

1. 原生 App 外壳（WKWebView + server 生命周期）
2. 内置 Node/Python/adb 运行时
3. 自动设备发现，去掉八位 ID 输入
4. DMG 构建、签名、公证流程
5. 用户协议/风险提示和第三方许可证页
6. 安装进度/相机重启等待已补在网页层

## 5. 当前源码版使用

```text
双击 workbench/Start-Menu.command
选择 2 连接相机
输入八位相机标识
浏览器自动打开
安装/刷机完成后点“退出工作台”或关闭 Terminal
```


## 6. 与 Android APK 的关系

DMG 和 APK 共用同一套 `web-dist` 前端与 `/api` 合约；macOS 后端保留 Node/Python，Android 后端用 Kotlin USB Host。  
详见 [跨平台架构](WORKBENCH_CROSS_PLATFORM_ARCHITECTURE_2026-12-01.md) 与 [实施计划](WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md)。
