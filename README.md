> **2026-12-08 0.5.1 发布**：[GitHub Release v0.5.1](https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.1)。v3.2 hybrid 正式签名（EC P-384 + ML-DSA-65）、Android 17/小米 14 真机验证、共享前端界面优化；旧 debug 版需卸载后安装。详见 [发布说明](release/RELEASE_NOTES_0.5.1_2026-12-07.md)。
>
> **2026-12-07 0.5.0 发布**：[GitHub Release v0.5.0](https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.0)。能力包在线目录改为 GitHub Release + raw fallback，不再依赖个人站；a5CLI 继续 0.4.0。

> **2026-12-03 0.4.1 发布**：[GitHub Release v0.4.1](https://github.com/morningcraft/action5_enhance/releases/tag/v0.4.1)（APK + macOS DMG，SHA-256 见 release notes）。本轮修复 LUT 名称/Off、前屏 GUI/QS 语音、Android 包生命周期重连。

> **2026-11-29 解锁工具与安装工作台技术预览**：公开入口 `workbench/Start-Menu.command`，0.4 四包，公开模式/诊断/随包可选能力已接；技术预览包 `dist/workbench-public-preview-2026-11-29.zip`（外层未签名，候选包签名保留）。真机同 boot 安装/卸载/重装/回退已验；冷启动已通过；EDL 主机准备就绪，等现场换深刷线。计划：[release/PUBLIC_WORKBENCH_PLAN.md](release/PUBLIC_WORKBENCH_PLAN.md)。
> **2026-11-29 当前优先**：应用框架兼容暂停（分支 `spike/foundation-python-compat` @32cc52b，标签 `2026-11-29-app-framework-compat`），当前先做 0.4 稳定线的解锁/安装一站式 Web 工作台。应用框架兼容不合并、不构建、不签名。计划：[release/PUBLIC_WORKBENCH_PLAN.md](release/PUBLIC_WORKBENCH_PLAN.md)。

# Action 5 Enhance

## 双平台发布（CP6 收口，2026-12-02；未公开发布）

同一套响应式前端 + 同一份 `/api` 合约，分别发布 macOS DMG 与 Android APK：

| 平台 | 产物 | 支持范围 | 签名状态 |
| --- | --- | --- | --- |
| macOS（Apple Silicon） | `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | macOS 13+ / arm64（不支持 Intel） | ad-hoc，未公证；首次打开需右键「打开」 |
| Android 手机/平板 | `dist/android/Action5Workbench-2026-12-01-public.apk`（本版 Android 真机自取 ABL 已通过） | Android 8.0+（API 26）；已在 Xiaomi 14 验证 | Android Debug（公开构建仍建议换发布签名） |

当前状态与边界（详见 [发布说明](release/RELEASE_NOTES_2026-12-02.md) 与
[开源许可清单](release/OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md)）：

- CP0–CP5A 已完成（CP4 EDL 写入/二次 Root、CP5A 原生 ADB Root 验收均已真机通过）；
  **CP5B 包导入/安装/回退已完成并真机通过**；Android 端已开放包管理（随包基础包 + 导入可选包）。
- **公开构建**保留 Qualcomm Firehose loader（按用户决定本地打包，再分发许可风险由发布方承担），
  但**不再打包候选 ABL**：EDL 备份后由 App 从本机 stock `abl_a`/`abl_b` 现场派生。
- macOS DMG 与公开 APK 已使用同一份共享前端（`web_dist_sha256=8f629c78…`）；Android 仍为 debug 签名，
  macOS 仍为 ad-hoc/未公证，正式对外分发前需用户确认发布签名策略。
- 公开前硬门禁：`workbench/verify-release.mjs` 退出码 0（双平台同 `web_dist_sha256`、
  同 `contract_version`、签名/材料边界/许可文本达标）。

下载/校验（本地路径，未上传网络）：

```sh
# 产物完整性（SHA-256 清单见 dist/release-notes/2026-12-02/）
shasum -a 256 dist/macos/Action5-Workbench-2026-12-01-macOS.dmg
shasum -a 256 dist/android/Action5Workbench-2026-12-01-public.apk

# 双平台结构/哈希/签名/材料边界一键校验（只读）
node workbench/verify-release.mjs --report dist/release-notes/2026-12-02/verify-report.json

# macOS：DMG 校验与 App 签名状态（ad-hoc 时 spctl 拒绝属预期）
hdiutil verify dist/macos/Action5-Workbench-2026-12-01-macOS.dmg
codesign --verify --deep --strict "dist/macos/Action5 Workbench.app"
spctl -a -t exec -vv "dist/macos/Action5 Workbench.app"

# Android：签名与内置前端 hash
"$ANDROID_HOME/build-tools/35.0.0/apksigner" verify --print-certs -v dist/android/Action5Workbench-2026-12-01-public.apk
unzip -p dist/android/Action5Workbench-2026-12-01-public.apk assets/web/manifest.json
```

> **2026-11-24 当前状态**：target.6候选已封存；Phase A安装冒烟通过。**Phase B真机被目标Python运行时阻塞**（最小Python缺`mmap`/`resource`/`fcntl`）；target.7 WIP只修了探测/父目录/锁，未交付。详见[阻塞与Codex任务](release/PHASE_B_TARGET_RUNTIME_BLOCKER.md)。日常实验机0.4，未发布。

## SD3 历史开发基线（2026-11-22；由SD4追加）

SD3当时源码构建四包 **0.5.0**，Workbench 界面为 **1.1.0-dev (SD3)**。native 独立账本、签名/信任锚、安装/启动/更新/回退/卸载/恢复及 SDK 面板已有离线验证；日常实验机和 rc.5/rc.6 仍保持上述旧基线。新源码不等同于旧已签候选；真实相机适配/目标运行时与 SD4 示例尚未验收。[SDK运行合同](foundation/sdk/NATIVE_RUNTIME.md)。

## 构建与离线验收

需要 Python 3.10+ 和 Zig 0.16.0。命令中的 `zig` 可换成该版本编译器的绝对路径。构建仅使用此目录的源码、Python 标准库和 Zig 工具链。

```sh
python3 tools/build.py --zig zig --output dist/sdk-sd4
A5_ZIG=zig python3 -B -m unittest discover -s tests -v
python3 -B -m unittest discover -s capabilities/a5CLI -v
```

全仓历史回归仍使用既有0.4验收归档（默认`dist/workbench-acceptance`，可用`A5_ARTIFACTS`指向独立旧归档目录）；它不是新0.5构建输出，不要覆盖。新SD3测试会从源码构建自己的0.5夹具。

`dist/sdk-sd4/build.json` 记录 profile、协议、编译器版本及四个归档的 SHA-256。出厂文件在 fixture 中用合成内容和指纹代替。

```sh
test_area=$(mktemp -d)
python3 tools/lifecycle.py --fixture "$test_area/device" init
python3 tools/lifecycle.py --fixture "$test_area/device" install dist/sdk-sd4/a5-foundation-*.tar.gz dist/sdk-sd4/a5CLI-*.tar.gz
python3 tools/lifecycle.py --fixture "$test_area/device" boot
python3 tools/lifecycle.py --fixture "$test_area/device" status
python3 tools/lifecycle.py --fixture "$test_area/device" uninstall a5CLI foundation
```

遇到中断可用同一入口的 `recover`。已完成和已恢复的文件事务会留下独立回执。照片包首装目录为空。已装照片能力后，用户可在内置存储的 A5Enhance/LUT 放入自备 CUBE，使用机身 LUT 菜单重扫。

## 运行边界

生命周期入口执行模拟设备上的真实文件事务，并执行包内启动校验。模拟原厂服务只提供健康应答。双屏测试采用已安装的 a5CLI 请求代码和同一份 C 响应源码，通过两个模拟 GUI 进程检验两路回执及清理。

a5CLI 机内目录的可执行文件是 `a5CLI/a5CLI`，`bin/a5cli`、`bin/c5` 及旧位置 `c5` 为命令别名。主机脚本、屏幕转码和回归测试随源码提供。

设备端 systemd、原厂 GUI、双屏 ScreenView 和实拍已在 FF23 按 M6 验收。Workbench 已使用新协议验证默认安装、签名导入、安装、卸载和恢复。独立相机适配层已在 M6 同机验收，最终连续事务无需 QS。
本机新增：`foundation/prep/` 9008/EDL 解锁与恢复后端、Workbench「设备准备」面板、零依赖便携构建器；这些只做过离线/虚拟会话测试，未做真机 EDL 会话。正式签名身份与公开组合许可仍待复核。

[源文件清单](RELEASE_ALLOWLIST.csv) · [许可说明](NOTICE.md)

## 设备准备（EDL）与零依赖便携

原厂/未 Root 相机：Workbench「设备准备」页按 `identify → 9008 unlock → Root ADB → 安装` 运行，自研路线只需 loader（APK 本地打包），候选 ABL 由机内 stock 现场派生；仓库不附带镜像/ABL。后端在 `foundation/prep/`，离线测试覆盖虚拟 Firehose/GPT 会话。

零依赖便携版内置 Node/Python/adb/libusb/pyusb/edlclient：

```sh
python3 tools/build-portable.py \
  --candidate dist/m6/Action5-1.0.0-rc.6 \
  --runtime-dir "/path/to/old/runtime" \
  --output dist/portable/1.0.0-rc.6 --smoke
```

## 实机与候选入口

当前使用签名候选的 `workbench/Start-Camera.command`，输入受支持相机的八位机身标识。相机需已有Root ADB，并停在普通取景、退出弹窗。默认安装Foundation+a5CLI，可选能力包与其签名一起导入；回退、卸载和中断恢复均先查看计划与回执。

```sh
python3 tools/build-candidate.py --zig zig --packages dist/sdk-sd4 --output /tmp/action5-local-candidate
```

输出目录必须全新。构建器会编译安装器短时启动适配库并生成本批候选签名。若开发者直接运行源码工作台，先用 `python3 tools/build-warm-runtime.py --zig zig` 生成默认运行库；日常用户使用候选内配套归档与公钥。[复建与核验](REPRODUCE.md)。

`tools/camera_acceptance.py` 和适配层的rc.27隔离恢复属于历史同机实验工具，不是当前普通用户安装入口。工作台不承诺旧整包自动迁移。旧 `build-workbench-review.mjs` 也不替代当前候选构建器；早期流程见研究工作区历史回执。

## 知识库与 SDK

从 [Action 5 知识库](knowledge/README.md) 查看目标准入、系统管线、能力、证据和保护边界。二次开发从 [SDK](foundation/sdk/README.md) 和 [example-health](examples/example-health/README.md) 开始。原生 capability SDK 的完整改造计划见 [foundation/sdk/PLAN.md](foundation/sdk/PLAN.md)。


## 候选与公开边界

`tools/build-candidate.py` 根据已验四包基线生成 Workbench ZIP、macOS App DMG、独立能力包与完整源码包，并签署所有包与总清单。复建和核验见 [REPRODUCE.md](REPRODUCE.md)。按包回退通过当前设备持久事务恢复上一次包状态，另有处理中断操作的恢复入口。
