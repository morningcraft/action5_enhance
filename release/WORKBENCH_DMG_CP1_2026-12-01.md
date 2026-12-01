# Action 5 Workbench macOS 应用与 DMG（2026-12-01）

日期：2026-12-01  
状态：本地构建与自测已通过；真实相机未连接、未验收；ad-hoc 签名，未公证  
对应实施计划：macOS DMG 工作包（CP1）

## 1. 产物

| 产物 | 路径 | 大小 | SHA-256 |
|---|---|---|---|
| 应用 | `dist/macos/Action5 Workbench.app` | 295 MB（磁盘占用） | 目录产物；主程序哈希见下一行 |
| DMG | `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | 105,853,459 B（101 MiB） | `80693acee4a3e37940918b98c8e78a804692dc749ba3c19a8e03292e74763df1` |
| 主程序二进制 | `…/Contents/MacOS/Action5Workbench` | arm64 Mach-O | `8eb92daaa374c6e00454a90d6ca19a4647d9c551c281dda771bcd7197445eefb` |
| 校验清单 | `dist/macos/SHA256SUMS` | — | `shasum -a 256 -c` 通过 |
| 构建信息 | `dist/macos/BUILD-INFO.txt` | — | 版本/运行时/web hash/签名状态 |
| 自测日志 | `dist/macos/smoke-test.log` | — | 58 项断言全部通过 |

版本号：`2026-12-01`（`CFBundleShortVersionString`），`CFBundleVersion=1`，
Bundle id `com.action5.workbench`，最低系统 macOS 13.0，仅 Apple Silicon（arm64）。

## 2. 构建

单命令构建（在仓库根目录）：

```sh
bash workbench/macos/build.sh
```

脚本会依次完成：构建共享前端 `dist/macos/web-dist` → 准备内置 Node/Python/adb →
用 Command Line Tools 的 `swiftc` 编译原生 App（无 Xcode project）→ 收集资源 →
ad-hoc 签名 → `hdiutil` 生成 DMG → 校验 DMG 内容 → 输出 `SHA256SUMS` /
`BUILD-INFO.txt`。

构建机要求与说明：

- macOS 13+、Apple Silicon（内置运行时为 `darwin-arm64`）。本轮构建机为
  macOS 27.3 (26C5047e)。
- 只用 Command Line Tools：本机未同意 Xcode license，`Xcode.app` 的 swiftc 不可用；
  `build.sh` 固定 `DEVELOPER_DIR=/Library/Developer/CommandLineTools /usr/bin/swiftc`。
- 首次运行需要网络（Node/Python tarball、PyPI）；之后复用 `dist/macos/runtime/`。
- 可选环境变量：`A5_VERSION`、`A5_BUILD_NUMBER`、`A5_NODE_TARBALL`、
  `A5_PYTHON_TARBALL`、`A5_ADB`、`A5_SIGN_IDENTITY`（默认 `-` 即 ad-hoc）、
  `A5_SKIP_DMG=1`、`A5_SKIP_PIP=1`。

前端说明：构建优先调用 `workbench/build-web-dist.mjs` 生成平台无关的
`dist/macos/web-dist`；若该构建器不存在，则回退为直接复制 `workbench/web`
（并在构建日志中记录 warning）。本轮 web-dist hash 为
`1cdbb47415a2f99d40d93bfcc7207988477a8a69d101f3b5e0b25996b50cc836`，
App 内 `dist/web-dist/manifest.json` 与 `/api/capabilities` 返回的
`web_dist_sha256` 一致。

## 3. App 结构

```text
Action5 Workbench.app/Contents/
  Info.plist
  MacOS/Action5Workbench                 原生 AppKit 壳（快捷菜单/窗口/WKWebView）
  Resources/Action5-Workbench/           resourceRoot
    contract.json
    workbench/                           除 macOS 构建目录与其它平台目录外的后端源码
    foundation/
    tools/
    dist/workbench-acceptance/           内置能力包（四包 + build.json）
    dist/web-dist/                       共享前端 + manifest.json
    runtime/node/bin/node                Node v22.22.0
    runtime/python/bin/python3           Python 3.12.16（含 pyusb）
    runtime/platform-tools/{adb,fastboot}
    runtime/lib/libusb-1.0.0.dylib       libusb 1.0.30（LGPL-2.1）
    runtime/licenses/libusb-COPYING.txt
```

用户数据（首次启动自动创建，不入包）：

```text
~/Library/Application Support/Action5 Workbench/
  Packages/   Prep/   Images/   Logs/server.log
```

## 4. 内置运行时来源与版本

| 组件 | 版本 | 来源（本轮） | 备注 |
|---|---|---|---|
| Node | v22.22.0 | `/tmp/speed.node`（node-v22.22.0-darwin-arm64.tar.gz），sha256 `5ed4db0f…`；`build.sh` 依次回退 `$A5_NODE_TARBALL` → 本地文件 → `https://nodejs.org/dist/v22.22.0/node-v22.22.0-darwin-arm64.tar.gz` | 解压后 `runtime/node/bin/node`，构建时校验版本；保留完整发行目录（含 include 等，未裁剪） |
| Python | 3.12.16（cpython-3.12.16+20261124 aarch64-apple-darwin install_only） | `/tmp/python-standalone.tar.gz`，sha256 `431b99a9…`；回退 `$A5_PYTHON_TARBALL` → `https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16+20261124-aarch64-apple-darwin-install_only.tar.gz` | 解压后 `runtime/python/bin/python3`，构建时校验版本；pip 26.3 |
| Python 依赖 | pyusb 1.3.1 | PyPI `pip install pyusb`（构建时） | `python-deps.txt` 记录 `pyusb=1.3.1 libusb-backend`（构建机） |
| Python 依赖 | edlclient | PyPI 无该包名（`/pypi/edlclient/json` 返回 404） | **构建 warning**：EDL 写入依赖缺失；离线 fixture 不受影响 |
| adb / fastboot | Android Debug Bridge 1.0.41 / 37.0.1-15733141 | 复制 `/opt/homebrew/bin/adb`、`/opt/homebrew/bin/fastboot` 的真实文件（`cp -L` 解引用 symlink） | 打包后 `runtime/platform-tools/` 可直接运行 |
| libusb | 1.0.30 | 复制 `/opt/homebrew/lib/libusb-1.0.dylib`（best effort） | 许可证 `runtime/licenses/libusb-COPYING.txt`；App 启动 server 时把 `runtime/lib` 放进 `DYLD_FALLBACK_LIBRARY_PATH`，pyusb 可加载包内 libusb |

构建 warning 记录在 `dist/macos/build-warnings.txt`：本轮仅 edlclient 一项。

## 5. 启动与退出

启动（非 smoke 模式）：

1. 相机发现：解析 `ioreg -p IOUSB -l -w 0`，失败再读
   `system_profiler SPUSBDataType -json`，匹配 `OsmoAction5pro_SN:XXXXXXXX`
   取 8 位大写；`A5_CAMERA=XXXXXXXX` 或 `--camera XXXXXXXX` 可覆盖。
2. 0 台：NSAlert“请用 USB 连接 Action 5 Pro 后重试”，按钮「重试 / 退出」；
   多台：NSAlert 列出各机身标识供选择（最后一键为「退出」）。
3. 启动子进程（resourceRoot 内绝对路径）：
   `runtime/node/bin/node workbench/local-server.mjs --camera <SERIAL>
   --bundles <resourceRoot>/dist/workbench-acceptance
   --imports ~/Library/Application Support/Action5 Workbench/Packages
   --prep-state …/Prep --images …/Images
   --prep-python <resourceRoot>/runtime/python/bin/python3
   --web-dist <resourceRoot>/dist/web-dist --platform macos
   --label "2026-12-01 macOS 应用版"`。
   子进程环境变量：`PATH` 前置 `runtime/platform-tools` 与 `runtime/python/bin`，
   `A5_PYTHON` / `A5_PREP_PYTHON` 指向内置 Python，
   `DYLD_FALLBACK_LIBRARY_PATH` 指向 `runtime/lib`。
4. 读取 stdout 中 `http://127.0.0.1:<port>/`，再从首页 `<meta name="a5-session">`
   取一次性 session token；45 s 内未拿到地址则报错并展示 stderr 最后 20 行。
5. WKWebView 加载该地址；导航仅允许同源 loopback（`http://127.0.0.1:<port>`），
   其他链接取消并交系统浏览器打开（菜单「在浏览器中打开」）。
6. 菜单：关于 / 重新载入（⌘R）/ 在浏览器中打开（⌘⇧O）/ 退出（⌘Q）；窗口最小
   900×640，标题 `Action 5 Workbench`，副标题显示版本标签。

退出（Cmd+Q、菜单退出、关最后一窗都走同一路径）：

1. `applicationShouldTerminate` 中同步执行：`POST /api/shutdown`
   （带 session header，最多等 2 s）→ 未退出则 SIGTERM（等 2 s）→ 未退出则
   SIGKILL（等 1 s），确认 `Process` 退出；再按需回收残留子进程。
2. `applicationWillTerminate` 做兜底（仅当正常路径未完成时再次 stop），并输出
   smoke 关闭标记。
3. 实测退出后无残留 node/python 子进程（见 §7）。

## 6. 测试钩子

`--smoke-fixture`：不发现相机，用内置 Python 执行
`tools/lifecycle.py --fixture <临时目录>/camera init` 创建 fixture 相机，
以 `--fixture` 启动 server；从 App 侧请求 `/api/capabilities`（带 session），
windowed 模式下还会把共享前端加载进离屏 WKWebView 并让页面自己 `fetch`
`/api/capabilities`；最后打印单行 JSON 并走正常退出路径。

`--headless`：不创建窗口/WebView，其余相同。

输出标记（stdout，逐行）：

```text
A5_SMOKE_RESULT   {contract_version, platform, capabilities, web_dist_sha256, state_ok, mode, webview_*…}
A5_SMOKE_SHUTDOWN {stopped, server_running}
A5_SMOKE_ERROR    {stage, message}   # 失败时
```

自测命令：

```sh
/opt/homebrew/bin/node workbench/macos/smoke-test.mjs
```

`smoke-test.mjs` 会自动找 `dist/macos/Action5 Workbench.app`（缺失时调用
`build.sh` 构建），分别跑 windowed 与 headless 两轮，断言 58 项（见 §7）。

## 7. 已验证项（真实命令）

本轮实测记录（2026-12-01 19:54–19:57，构建机 macOS 27.3 arm64）：

- `bash workbench/macos/build.sh` 成功（exit 0）：编译、资源收集、ad-hoc 签名、
  DMG 创建、`hdiutil verify` 均通过。
- `node workbench/macos/smoke-test.mjs` 成功（exit 0，58 项断言 0 失败）：
  - windowed：exit 0，`mode=webview`，elapsed 1.77 s；
    `contract_version=1`、`platform=macos`、`capabilities.flash/edl/adb/shutdown=true`、
    `web_dist_sha256=1cdbb474…`（与 App 内 manifest 一致）、`/api/state` 200、
    WKWebView 加载完成、页面标题「Action 5 工作台」、页面内
    `fetch('/api/capabilities')` 成功；
  - headless：exit 0，`mode=headless`，elapsed 0.61 s，未创建窗口；
  - 两轮退出后均输出 `A5_SMOKE_SHUTDOWN {"server_running":false,"stopped":true}`；
  - 退出后 `pgrep -f local-server.mjs` 无新增 PID、`pgrep -f Action5Workbench`
    无残留、App 资源路径下无 node/python 残留。
- 用 LaunchServices 启动（等同 Finder 双击，不依赖 Terminal）：
  `open -W -n -a "$(pwd)/dist/macos/Action5 Workbench.app" --args --smoke-fixture --headless`
  → exit 0，进程自动退出；退出前后 `pgrep -f local-server.mjs` 集合不变。
- DMG 挂载后启动其中 App（同一方式）→ exit 0，挂载点内容仅
  `Action 5 Workbench.app`、`Applications` 链接、`开始使用.md`。
- 真实无相机启动：`open -n -a "<app>"` 后 App 进程存在，期间未启动本地
  Node/Python 子进程（弹窗内容由代码路径设定，本轮未自动点击，见 §9）。
- `codesign -dv --verbose=2` 可读：`Signature=adhoc`、
  `Identifier=com.action5.workbench`、`Sealed Resources … files=7417`；
  `codesign --verify --deep --strict` 通过。
- `spctl -a -t exec -vv` 对 App 返回 **rejected**（exit 3，ad-hoc 未公证，符合预期；
  见 §8）。
- `hdiutil verify` 校验 DMG CRC 通过；`SHA256SUMS` 中两条均可用
  `shasum -a 256 -c` 验证。
- App 内 `runtime/node/bin/node --version` / `runtime/python/bin/python3
  --version` / `runtime/platform-tools/adb version` 均可直接从包内运行；
  包内 Python 能创建 fixture、跑通 `package_bridge.py`（`/api/state` 200）。

## 8. 签名与 Gatekeeper 状态

- 当前为 **ad-hoc 签名**（`codesign --force --deep -s -`），没有 Developer ID，
  TeamIdentifier 为空，未 hardened runtime，未 notarize，未 staple。
- `spctl -a -t exec` 拒绝是预期结果；本机直接构建（无 quarantine 属性）可正常
  启动，网络分发/下载后首次打开可能被 Gatekeeper 拦截，`开始使用.md` 已写
  「右键→打开 / 系统设置→仍要打开」。
- DMG 本身也做了 ad-hoc 签名。
- 正式发布待办：Developer ID Application 证书（本机仅有 “WE Development”
  证书，未使用）、Hardened Runtime + 必要 entitlements、notarization + stapling、
  DMG 签名、发布 SHA-256 与 release notes。

## 9. 未验证项与已知限制

未验证（本轮没有相机、没有做任何设备操作）：

- 真实 Action 5 Pro 的 USB 发现（`OsmoAction5pro_SN` 实际读取）与
  `--camera` 模式 server 启动、真实设备状态/安装/回退全流程。
- 无相机弹窗的完整交互（重试/退出按钮人工点击）——只验证了 App 启动、
  提示路径不启动后端、进程可被回收（测试中强制结束）。
- clean machine（无 Homebrew、无 PyPI 网络）首次运行 EDL/pyusb 路径；包内
  libusb + `DYLD_FALLBACK_LIBRARY_PATH` 仅在构建机验证。
- Developer ID / 公证后的 Gatekeeper 行为。
- 旧 macOS 13–15、Intel Mac（包内运行时为 arm64，不支持 Intel）。

已知限制：

- **edlclient 缺失**：PyPI 没有 `edlclient` 包（404），App 内 Python 只有 pyusb；
  EDL 写入相关操作会在运行时报缺依赖。构建已记录 warning。
- **无相机 UX 未打磨**：当前只在启动时检查一次相机，弹窗提供重试/退出；
  没有“插线后自动等待/设备热插拔检测”的持续轮询。
- **信任公钥未接入**：App 启动 server 时未传 `--trust-key` 或 `--release-key`
  （与任务给定的启动参数一致）；内置包目录当前也没有 `build.json.sig`。
  用户自备能力包导入所需的信任公钥/签名清单需在发布前接入。
- **重复实例保护未实现**（任务中为可选项）：同时双击两次会启动两个 App/本地服务。
- **退出阻塞**：退出时主线程同步执行 shutdown（最多约 5 s），期间 UI 会短暂无响应。
- **包体较大**：App 295 MB / DMG 101 MiB；Node 运行时保留完整发行目录
  （含 include 等）未裁剪，后续可瘦身。
- **无自定义 App 图标**（系统默认图标）。
- App Transport Security 仅为 loopback 打开例外（`NSAllowsLocalNetworking`、
  `NSAllowsArbitraryLoadsInWebContent`、`127.0.0.1`/`localhost` exception）；
  配合 WKWebView 同源导航限制使用。
- 构建依赖本机 Command Line Tools；未接受 Xcode license 的环境不影响本脚本
  （固定使用 CLT），但没有 CLT 的机器无法构建。

## 10. DMG 内容与发布合规

DMG 内只有：

```text
Action 5 Workbench.app
Applications -> /Applications
开始使用.md
```

构建脚本会检查并拒绝以下内容进入 App/DMG：`*.img`、`*.bin`、`abl*`、
`devinfo*`、`userdata*`；同时 App 资源不包含 `workbench/macos` 构建树、
其它平台源码目录、`__pycache__`、`.DS_Store`。即不包含作者 ABL、作者 devinfo、
厂商分区镜像或任何人的 userdata。用户自备材料需自行放入 Images 并校验 SHA-256。

第三方组件：Node（MIT，随发行目录 LICENSE）、Python（PSF）、pyusb（BSD）、
adb/fastboot（Android SDK 许可）、libusb 1.0.30（LGPL-2.1，许可证文本随包）。
公开开源发布前仍需逐组件许可与源码可获取性复核（与项目既有发布门禁一致）。

## 11. 本轮文件清单

新增/修改（写作用域内）：

```text
workbench/macos/Sources/main.swift
workbench/macos/Sources/LaunchOptions.swift
workbench/macos/Sources/AppDelegate.swift
workbench/macos/Sources/WorkbenchServer.swift
workbench/macos/Sources/CameraDiscovery.swift
workbench/macos/Sources/HTTP.swift
workbench/macos/Sources/SmokeRunner.swift
workbench/macos/Info.plist
workbench/macos/build.sh
workbench/macos/smoke-test.mjs
workbench/macos/开始使用.md
release/WORKBENCH_DMG_CP1_2026-12-01.md
dist/macos/**（构建产物，git 忽略）
```

未改：`workbench/web`、`workbench/local-server.mjs`、`workbench/contract.*`、
`tests/`、`release/` 其它文件、Android 目录。前端只读使用
`workbench/build-web-dist.mjs`（CP0 维护）产出 `dist/macos/web-dist`。

## 12. 复现与验收命令

```sh
# 构建（含 DMG）
bash workbench/macos/build.sh

# 自测（自动构建/使用现有 App）
/opt/homebrew/bin/node workbench/macos/smoke-test.mjs

# 校验产物
cd dist/macos && shasum -a 256 -c SHA256SUMS
codesign --verify --deep --strict "Action5 Workbench.app"
hdiutil verify Action5-Workbench-2026-12-01-macOS.dmg

# Finder 式启动（无需 Terminal；fixture 自检后自动退出）
open -W -n -a "$(pwd)/dist/macos/Action5 Workbench.app" --args --smoke-fixture --headless
```

## 13. 后续待办（macOS 侧）

1. 在有相机的机器上验收：真实 USB 发现、多台选择、`--camera` 模式 server、
   设备准备/安装/回退页面流程。
2. Developer ID 签名 + Hardened Runtime + notarization + stapling；更新发布文档。
3. 接入用户信任公钥/签名清单，使自备能力包导入可用。
4. 无相机/掉线时的持续等待与重试 UX；重复实例保护。
5. 运行时瘦身（Node include/文档、可选裁剪）与自定义 App 图标。
6. 包内 Python 的 edlclient 供应方案（自建 wheel 或随包源码），并做 clean
   machine EDL/pyusb 验收。
