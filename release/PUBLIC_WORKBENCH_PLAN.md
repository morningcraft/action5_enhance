# 公开解锁 + 安装一站式 Web 工作台（0.4 技术预览）

2026-11-29。应用框架兼容暂停后当前唯一优先级。目标不是应用框架/第三方组件平台，而是把 **原厂相机准备/解锁 → Root 安装能力包 → 更新/回退/恢复** 做成普通技术用户可以走通的本机 Web 工作台。

## 定位

- 首发平台：macOS 14+；Chrome/Edge 本机访问。
- 设备：Action 5 Pro `qcs8550_ac204`，已记录 profile/固件范围；跨固件不外推。
- 发布线：**0.4 稳定四包**（Foundation 0.4.2 / a5CLI 0.4.0 / photo-enhance 0.4.1 / devtools-ui 0.4.0），不使用 target.5/6/8 测试线。
- 发布级别：technical preview / early access，不是 1.0/普通消费级。
- 浏览器不直接做 9008 写入；本机 Node 服务 + Python `foundation/prep` 后端负责 USB/EDL，浏览器负责引导、确认、进度和恢复。

## 当前进度（2026-11-29）

- **解锁工具（1/4）**：公开启动器/菜单、0.4 bundles、公开模式服务端保护、技术预览 UI、支持范围、诊断导出已实现；fixture 下页面/状态/安装可用。
- **解锁工具（2/4）**：`foundation/prep` 状态/识别/解锁/恢复已接；四件材料已校验 ready、pyusb/edlclient 可用、普通 USB identify 成功；**尚未进入 9008/未写入**。
- **解锁工具（3/4）**：随包照片/工程可选包导入、四包安装/回退/卸载、诊断、恢复入口已走 fixture；**真机同 boot 已完成四包安装、照片包卸载/重装/回退**，媒体/LUT/设置保留；冷启动经现场重插后通过，四包自启。
- **解锁工具（4/4）**：可从已签 0.4 Workbench 候选重组未签名外层技术预览 ZIP；正式签名/公证未完成；真机安装链路已验，冷启动待现场。
- 预览构建：`python3 -B tools/build-public-preview.py --candidate dist/m6/Action5-1.0.0-rc.6 --output dist/workbench-public-preview-2026-11-29 --date 2026-11-29 --smoke`。
- 最终预览 SHA-256：`930fce88591b0f8d43adc11a8bf610a259e67a34068e33b6cdae0c01829ed50f`。
- 说明：外层预览未签名；四包和候选 Workbench 的签名/摘要来自已签候选。真实 EDL 写入仍未做；冷重启后需现场重插/唤醒。
- 真机证据：`action5/notes/evidence/2026-11-29_public_workbench_real/RESULT.md`，台账 T-678~T-681。

## 范围

### 必须

1. **设备准备**
   - 普通 USB 识别相机身份；
   - 检查 PyUSB/edlclient/ADB 依赖；
   - 引导用户自备四件材料，校验 SHA-256；
   - 单会话 9008：备份两遍、空写自检、写入、逐段回读、复位；
   - 失败回滚、恢复原厂引导、状态机持久化。
2. **安装**
   - Root ADB 状态、机型/profile/固件/空间检查；
   - 0.4 四包导入/签名/摘要；
   - 安装计划、应用、健康检查、中断恢复；
   - 更新、回退、独立卸载；LUT/设置/媒体保留边界。
3. **可用性**
   - 一个入口、单一错误语言、下一步提示；
   - 诊断导出默认本地、脱敏、用户预览；
   - 重启后 USB 未自动枚举的提示（重插 + 仅充电/进充电）；
   - 本地 session token、127.0.0.1、无网络依赖。
4. **发布材料**
   - 支持矩阵/已知问题/README/Quickstart/FIRST_RUN/RECOVERY；
   - 源码、许可证、第三方声明、构建入口；
   - 签名包和校验值；正式 macOS 公证在后期另列。

### 非目标

- 应用框架兼容/扩展能力/PTC/CUA/第三方组件 SDK；
- 视频 LUT/长录/热稳；
- 浏览器直接 WebUSB 9008 写入（先由本机后端）；
- Windows/Linux 同步首发（单独验收）；
- 官方 DJI 固件/工程 ABL/LUT 资产再分发。

## 现有资产

- `workbench/`：本机 Node 服务、网页、设备准备/包安装 API、target-test 代码；
- `foundation/prep/`：主机侧 EDL 准备/恢复后端与 CLI；
- `dist/workbench-acceptance/`：0.4 四包与签名材料；
- `action5/open_tool/`：历史公开工作台/rc.27，可作 UI/流程参考，不作为新基线。

## 里程碑

### 解锁工具（1/4）：公开模式骨架（先做）

- 从 main 拉 `feat/public-workbench`；
- 移除/隔离 target-test 与 Phase B 分支逻辑，不改变 target 测试线；
- 用 0.4 稳定包启动 `workbench`，完成 offline fixture + 真机只读 smoke；
- 统一启动入口（macOS），显示“技术预览/0.4/非 target8”。

验收：不出现 TARGET TEST/Phase B banner；离线 fixture 与 0.4 packages 可完成 install/rollback/uninstall；无相机数据破坏。

### 解锁工具（2/4）：解锁/准备闭环

- 将 `foundation/prep` 状态/identify/unlock/restore 接入现有设备准备 panel；
- 材料准备页、依赖检查、失败恢复、日志脱敏；
- 用可牺牲设备完成一次真实 9008 解锁+恢复（需单独授权）；
- 不在普通用户默认路径提供无确认写入。

验收：已有 root 用户可跳过；原厂用户按页面完成准备并 root；失败可恢复；没有材料时不写入。

### 解锁工具（3/4）：安装/恢复/诊断打磨

- 四包安装、更新、回退、卸载、中断恢复完整走通；
- 错误分类/下一步、空间预算、恢复入口；
- diagnostics 导出预览/脱敏；
- 冷启/重启后重连提示；
- 文档和一键启动。

### 解锁工具（4/4）：技术预览发布

- 干净源码重建、签名/校验、许可证/第三方审计；
- macOS 公证（如发布二进制）；
- 公开 README/支持矩阵/known issues/反馈模板；
- 只发布 0.4 技术预览，不发布应用框架兼容能力。

## 验收标准

- 干净 fixture：install/update/rollback/uninstall/recover 全通过，无 pending。
- 真机：只操作匹配相机；root 后安装、冷启、出片、回退、卸载通过；用户 LUT/设置/媒体保留。
- 解锁：在可牺牲设备完成一次完整准备/恢复；材料错误时在写入前拒绝。
- 安全：不自动上传照片；本地 token；不默认暴露网络；不把 target-test 私钥/测试策略带入公开包。
- 证据：每一步回执、版本/摘要、设备/profile、失败原因；不把 fixture 当目标验收。

## 当前第一件事

先完成“解锁工具（1/4）”的公开模式审计：确定 `workbench` 的 target-test/PhaseB 分支点，建立 public launch 与 0.4 bundles，并做一次 offline/真机只读 smoke。之后才接 EDL 写入。
