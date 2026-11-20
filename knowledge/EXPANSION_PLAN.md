# 知识库扩写计划（Lead 主写，Codex 补细节）

> 接手状态（2026-11-20）：Codex基于Lead提交d939922已完成C1–C4文档补充与源码范围复核；程序、候选与设备不变。结果与交回Lead的边界见§6。
> 目标：把 `knowledge/` 从“入口+边界”扩成可读、可复核的 A5 知识库。
> 分工：Lead 写架构、系统管线、照片能力主体；Codex 补自己实现的组件细节、SDK/包生命周期和证据范围，并做技术复核。
> 约定：新增/改写内容必须带证据等级（`源码` / `离线` / `同机` / `跨机`）与源码或回执链接；不写私有路径、序列号、原始日志或未证实推断。

---

## 1. 文档归属

| 文档 | 主写 | Codex 补充/复核 |
| --- | --- | --- |
| `README.md` | Lead | 检查入口是否完整 |
| `ARCHITECTURE.md` | Lead | 包清单/事务/warm reload 字段与流程复核 |
| `PIPELINES/camera-photo.md` | Lead | 调用点、JPEG packet、metadata/DNG 细节复核 |
| `PIPELINES/camera-preview.md` | Lead | front mirror、AB24、帧计数与回退细节复核 |
| `PIPELINES/media-write.md` | Lead | 相册索引、writer 事务、DNG 预览复核 |
| `PIPELINES/boot-systemd.md` | Lead | unit/drop-in、warm reload 启动上下文复核 |
| `PIPELINES/power-thermal.md` | Lead | 充电启动/S2/AOD 门细节复核 |
| `PIPELINES/edl-root.md` | Lead | 已有 Root ADB 前置、prep 状态机边界复核 |
| `CAPABILITIES/photo-lut.md` | Lead | CPU LUT/元数据/浓度实现复核 |
| `CAPABILITIES/liveview-lut.md` | Lead | 取景处理/前屏镜像细节复核 |
| `CAPABILITIES/photo-2x-crop.md` | Lead | 几何/ROI/取景裁切复核 |
| `CAPABILITIES/jpeg-raw.md` | Lead | DNG 全幅/预览修正复核 |
| `CAPABILITIES/lut-catalog.md` | Lead | catalog 扫描/缓存/ID 复核 |
| `CAPABILITIES/a5CLI.md` | **Codex** | 命令、路径、限制、真机证据 |
| `CAPABILITIES/engineering-ui.md` | **Codex** | FactoryMode 注入、开关、边界 |
| `CAPABILITIES/package-lifecycle.md`（新增） | **Codex** | 四包协议、安装/回退/中断恢复/warm reload |
| `CAPABILITIES/sdk-tools.md`（新增） | **Codex** | `a5ext` tool SDK 与未来 native slot 计划的关系 |
| `EVIDENCE/README.md` | **Codex** | 补充 rc.6/EDL/便携/未验边界 |
| `SAFETY.md` | Lead | Codex 复核 device 前置与 updater 风险 |
| `DEAD_ENDS.md` | Lead | 复核判据是否仍适用 |

样式：每篇 40–120 行；先结论，再路径/实现，再失败回退，再证据与限制。不要复制大段源码，引用文件即可。

---

## 2. 已写主体（Lead）

本轮已扩写：

- `ARCHITECTURE.md`：四包/进程/启动/数据/事务/信任边界
- `PIPELINES/camera-photo.md`：原生 JPEG 节点→job→camera hook→CPU 编码→metadata→DNG
- `PIPELINES/camera-preview.md`：取景/显示/viewport/前屏镜像/GUI
- `PIPELINES/media-write.md`：JPEG packet、原厂 writer、相册索引、DNG 预览
- `PIPELINES/boot-systemd.md`：unit/drop-in/launch.sh/boot 校验/场景库
- `PIPELINES/power-thermal.md`：电源门、热约束、充电/睡眠边界
- `PIPELINES/edl-root.md`：原厂前置、EDL 准备/恢复、材料与安全
- `CAPABILITIES/photo-lut.md`、`liveview-lut.md`、`photo-2x-crop.md`、`jpeg-raw.md`、`lut-catalog.md`
- `SAFETY.md` / `DEAD_ENDS.md` 复核补充
- `README.md` 导航与阅读顺序

我在需要 Codex 补细节的位置放了：

```html
<!-- CODEX-SUPPLEMENT: 说明需要补什么 -->
```

不要删除标记；补完后改成：

```html
<!-- REVIEWED-BY-CODEX: YYYY-MM-DD -->
```

---

## 3. Codex 任务

### C1 架构/管线细节

- 在 `ARCHITECTURE.md` 补：`active-packages.json`/manifest 字段、事务 scope、warm reload 的启动上下文与恢复条件、包依赖/回退规则。
- 在 `camera-photo.md` 补：`libgst_frwk_base` 调用点范围、`A5Job` 字段、`packet_buffer` 的 JPEG 容器结构、EXIF/XMP 写入点、`dng_preview_metadata` 的 writer 识别与 IFD 修正。
- 在 `camera-preview.md` 补：`wp_viewport` 拦截范围、front mirror 信号、AB24 缓冲、约 30 fps 的计数口径。
- 在 `media-write.md` 补：`AC004.db`/相册索引的只读验证方式、writer 事务边界。
- 在 `boot-systemd.md`/`power-thermal.md` 补：warm reload 短时上下文、同 boot/PID/nonce 绑定、充电启动 S2 的已验边界。

要求：只写已实现、已有回执的行为；不确定的标“未验证”。

### C2 自有组件文档

- `CAPABILITIES/a5CLI.md`：命令表、安装路径/别名、只读与可写边界、真机证据、未验项。
- `CAPABILITIES/engineering-ui.md`：FactoryMode/二次下拉注入点、开关文件、双屏行为、回退方式。
- `CAPABILITIES/package-lifecycle.md`（新建）：四包 manifest、安装/更新/按包回退/卸载、中断恢复、warm reload、失败边界。
- `CAPABILITIES/sdk-tools.md`（新建）：`a5-sdk-tool/v1` 的 pack/validate/sign/install/run/uninstall；与 `foundation/sdk/PLAN.md` 的 native slot 计划分开写，不能把计划写成已实现。

### C3 证据索引

更新 `EVIDENCE/README.md`：

- 保留 E01–E10；
- 增加 rc.6：EDL/便携/SDK 计划为**离线**，没有真机 EDL；不要写成通过；
- 明确设备最后证据仍是 11/19，当前没有重新读设备；
- 每条加源码/回执路径，不写私有日志和原始身份。

### C4 技术复核

- 逐篇核对 Lead 写的代码引用（路径/函数/常量）；
- 发现实现与文档不一致时，直接修正文档，并在提交说明列出；
- 不修改 `SAFETY.md` 的硬约束，除非有新的设备证据。

---

## 4. 验收

```sh
python3 tools/check-knowledge.py
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
```

- `check-knowledge.py` 通过（页数/链接/SVG）；
- 所有链接可解析；
- 无私有序列号、绝对用户路径、私有备份目录等敏感内容；
- 每篇有证据等级与限制；
- Codex 补充部分有 `REVIEWED-BY-CODEX` 标记；
- 知识库改动与代码/候选分开提交。

---

## 5. 提交约定

- Lead 主体：`docs(knowledge): expand architecture and photo pipelines`
- Codex 补充：`docs(knowledge): add CLI, engineering UI, package lifecycle and SDK details`
- 不要把知识库改动和代码改动混在一个 commit；候选重建在知识库稳定后单独做。


## 6. Codex 完成与交回 Lead（2026-11-20）

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

| 任务 | 结果 |
| --- | --- |
| C1 架构/管线 | 补实际manifest/运行路径/事务scope、四虚表字节偏移与A5Job、24B三JPEG包、writer/IFD校验、ROI/viewport/前屏计数、启动凭据及EDL恢复边界 |
| C2 组件页 | 补齐a5CLI、工程界面、package-lifecycle、sdk-tools四页；工具SDK和未来native slots明确区分 |
| C3 证据索引 | 保留E01–E10，逐条补源码/用例；新增E11–E13，明确rc.6仅离线/计划，最后设备证据仍为11/19 |
| C4 技术复核 | 复核Lead页的引用/常量/作用域，修正下列偏差；SAFETY原有硬约束原文保留，仅追加对应既有E08的澄清 |

### 已按源码修正的重点

1. Foundation是oneshot校验，Wants不等于Requires；foundation-status位于/run，active清单没有独立feature字段；用户数据与安装拥有路径分别管理。
2. EDL会写devinfo/ABL/userdata，不是“不会改引导”；restore实际顺序为devinfo→abl_a→abl_b→可选userdata，不能将HTTP400当作已写/未写的判据。
3. 槽A备份可能本来就是工程ABL；材料名abl-factory不证明是量产原厂镜像，摘要校验不代替来源证明。
4. A5Job的raw是NV12路径而非DNG开关；pending可能早于异步帧就绪；JPEG返回有4秒等待上限，不承诺零延迟。
5. DNG按真实预览SOF修正TIFF四个宽高值，不改SOF、strip偏移或CFA；原writer失败不被文档包装成保存必成功。
6. 日常B路径的ROI/画幅在lv_hook选样本，不能把所有裁切归给viewport；AB24候选与默认构建分开，前屏clone和后屏fps不能相加。
7. shell没有screenview/capture子命令；未知命令回落help，不能只凭退出0判断成功。旧get_status可能包含身份/网络信息，不能和脱敏diagnostics混用。
8. SDK文件scope限制的是安装阶段；签名和Python导入隔离不等于Root运行沙箱。native slots/预算尚未实现。
9. E02历史相册/RAW与E09本轮普通JPEG验证区分；元数据、帧计数和像素/实屏是不同证据。

### 本轮验证

- check-knowledge通过：24页、176条本地引用（含SDK/示例页计数）、topology SVG有效；补充点均有日期标记。
- 主单元套件发现206项：192通过，14项因未提供独立portable runtime跳过；另CLI套件34项通过。合计226通过/14跳过。
- 已封存rc.6便携产物的只读一致性测试执行；需新建便携运行树的条件集成测试没有运行，不重建候选。
- 目录/唯一设备身份/私钥内容扫描通过；技术页无剩余CODEX-SUPPLEMENT（本文示例除外）。
- 250个knowledge外既有文件及封存候选摘要保持基线，没有程序/候选/设备变更。

### 交回 Lead

- 知识库文档单独提交；候选源码包仍是此前冻结快照，没有因为补文档而重签。后续若要包含本轮文本，按单独候选工作重建/验证。
- rc.6新EDL后端仍未跑真机；便携包离线启动/依赖齐全不代表9008写入安全验收。不要把本次离线复核升级为设备通过。
- 保留SAFETY的原始保护对照机约束；若要在面向用户的叙述中区分“原厂状态但已获授权的实验机”与“受保护stock/reference机”，由Lead在不扩大授权的前提下统一术语。
- native slot计划还需单独实现与验收；其调用契约/预算不是恶意原生代码的隔离证明，不在本次文档任务实现该计划。

## 7. Lead 复核结果（2026-11-20）

- 复核 Codex 提交 `8b19b26`：24 页/176 链接通过；主套件 206 项（192 通过、14 项便携运行时条件跳过）与 CLI 34 项通过；`git show --check` 干净，提交仅动 `knowledge/`。
- 抽查 EDL 恢复顺序、native JPEG 槽位/调用域、JPEG 24B 包、a5CLI 命令表与 a5ext 子命令，均与当前源码一致。
- 复核修正两处文档问题：`README.md` 仍写“入口是已 Root 相机”，与新增设备准备页矛盾；`PIPELINES/power-thermal.md` 出现两个 `## 3` 编号。
- 未重建候选/便携包；知识库改动不影响已签 rc.5/rc.6 产物，源码包仍是旧快照。正式发布前需在知识库冻结后单独重建并重验。
- 未操作设备；rc.6 EDL/便携仍只有离线证据，native slots 仍为计划。
