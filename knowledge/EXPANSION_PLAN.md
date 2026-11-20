# 知识库扩写计划（Lead 主写，Codex 补细节）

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
