# SDK 改造计划（给实现者）

> 目标文件：`foundation/sdk/PLAN.md`
> 适用范围：`action5_enhance`，Action 5 Pro profile `ac204-b4deabe-5.15.123-ab602`。
> 本文是实施要求，不是历史说明。现有四包、Workbench 1.0.0-rc.5 和已签候选**不得改写**；新 SDK 作为后续版本追加。
> 原则：先做**受控插槽（slots）**，不开放任意 `LD_PRELOAD`/任意偏移 hook。

---

## 1. 现状与问题

当前 SDK 只有一层：

- `a5-sdk-tool/v1`：用户显式运行的 Python 工具包；
- `tools/a5ext`：`pack/validate/sign/verify/plan/import-test/install/run/uninstall`；
- `examples/example-health`：只读 Foundation 健康状态；
- 代码：`foundation/sdk/{a5_sdk.py,manifest.py,on_camera.py,sdk_device.py}`。

问题：

1. 社区只能写“跑一次、读状态”的 Python 工具，**不能写进程内能力**；
2. 原计划要求 `a5_shim.h`、hook 模板、`example-ui-toggle`，目前没有；
3. “通用原生回调接入”在 `foundation/sdk/README.md` 中被标为独立设计项，没有 API、没有示例、没有测试；
4. 如果直接开放任意 `LD_PRELOAD`，第三方包可以拦截任意符号、任意写文件，安全边界不可控。

结论：**保留 tool SDK，新增受控的 native capability SDK（插槽制）**。工具 SDK 负责“显式运行”；native SDK 负责“在 Foundation 控制下处理指定边界”。

---

## 2. 目标 API：两层、五个插槽

### 2.1 层一：Tool SDK（保持）

- API：`a5-sdk-tool/v1`，不变；
- 用途：状态读取、诊断、批处理、显式设备操作；
- 签名/安装/运行沿用 `a5ext`。

### 2.2 层二：Native Capability SDK（新增）

API：`a5-capability-sdk/v1`。

能力包提供一个或多个 `slot` 实现；Foundation 在启动时加载，按固定顺序调用。**能力包不能自行决定 `LD_PRELOAD` 列表、不能拦截任意符号。**

首批五个插槽：

| slot | 调用位置 | 输入/输出 | 允许副作用 | 预算 |
| --- | --- | --- | --- | --- |
| `jpeg-return` | 相机照片 JPEG 返回路径（现有 `camera_hook`/`jpeg_return` 边界） | 输入：JPEG 字节/尺寸/元数据；输出：替换 JPEG 或原样返回 | 只能返回新 buffer；不得写原厂 buffer、不得改文件系统 | ≤ 80 ms/张 |
| `preview-frame` | 取景显示样本（现有 `preview_hook`/liveview 边界） | 输入：显示帧（只读）；输出：可选显示副本/不处理 | 只能改显示副本；不得改录像/照片 | ≤ 8 ms/帧 |
| `gui-page` | GUI 菜单/页面模型（现有 `gui_hook` 注入边界） | 输入：页面注册上下文；输出：新增页面描述/回调 | 只能操作自己的页面对象；不得改原厂控件/信号 | 初始化 ≤ 100 ms，回调 ≤ 20 ms |
| `device-command` | 机内命令分发（a5CLI 扩展点） | 输入：命令名+JSON；输出：JSON/退出码 | 只能使用 Foundation 提供的设备 API | ≤ 5 s/命令 |
| `photo-geometry` | JPEG 几何（2x/裁切） | 输入：尺寸/裁切意图；输出：裁切矩形 | 只读参数；不允许改传感器/流配置 | ≤ 1 ms/张 |

> 现有四包继续走内部实现，不强制迁移到 SDK 插槽；新 SDK 是**社区能力的稳定边界**，内部可逐步复用。

### 2.3 ABI 结构（示例；精确布局以已实现头文件为准）

`foundation/sdk/include/a5_capability.h`：

```c
#define A5_CAPABILITY_ABI 1
#define A5_SLOT_JPEG_RETURN    (1u << 0)
#define A5_SLOT_PREVIEW_FRAME  (1u << 1)
#define A5_SLOT_GUI_PAGE       (1u << 2)
#define A5_SLOT_DEVICE_COMMAND (1u << 3)
#define A5_SLOT_PHOTO_GEOMETRY (1u << 4)

typedef struct {
    uint32_t abi;              /* A5_CAPABILITY_ABI */
    uint32_t slots;            /* 本库实现的 slot 位图 */
    const char *id;            /* 包 id，必须与 manifest 一致 */
    const char *version;
} A5CapabilityInfo;

typedef struct {
    uint32_t abi, width, height;
    const uint8_t *data; size_t size; /* 输入 JPEG（只读） */
    const char *metadata_json;
    uint8_t *out; size_t out_capacity;/* 输出 buffer（由 SDK 提供） */
    size_t out_size;                  /* 输出长度；0=原样返回 */
} A5JpegRequest;

/* 每个 slot 一个导出函数；未实现的 slot 不需要导出 */
int a5_slot_jpeg_return(A5JpegRequest *request, char *error, size_t error_size);
int a5_slot_preview_frame(A5PreviewRequest *request, char *error, size_t error_size);
int a5_slot_gui_register(const A5GuiContext *context, char *error, size_t error_size);
int a5_slot_device_command(const char *name, const char *input_json,
                           char *output_json, size_t output_size, char *error, size_t error_size);
int a5_slot_photo_geometry(const A5GeometryRequest *request, A5GeometryResult *result,
                           char *error, size_t error_size);
```

要求：

- 所有结构体带 `abi` 或 size 字段，向后兼容只能追加；
- 返回值：`0` 成功，非 0 失败（Foundation 记录并回退）；
- 不允许在 slot 内阻塞等待 UI、Binder、网络、睡眠；
- 失败必须回退原厂行为，能力包不能使相机不可用；
- 不提供任意函数指针/符号注入接口。

---

## 3. Foundation 侧实现

### 3.1 加载器

新增 `foundation/runtime/capability_slots.py`（或 C 加载器；建议 Python 管理 + C 小 wrapper）：

- 读取已安装能力包的 manifest，收集 `sdk.slots`；
- 只加载 `/data/local/a5-2x/capabilities/<id>/*.so`；
- 校验：包签名、ABI、profile、slot 位图与 manifest 一致；
- 按固定顺序加载；加载失败的包不阻塞 Foundation，记录 `last-error`；
- 暴露状态：`/run/a5-2x/sdk/status.json`（包 id、slot、版本、loaded、last_error）。

### 3.2 manifest 扩展（protocol 2 兼容）

能力包 manifest 增加可选字段：

```json
{
  "sdk": {
    "api": "a5-capability-sdk/v1",
    "abi": 1,
    "slots": ["jpeg-return", "device-command"],
    "libraries": ["liba5_cap_example.so"],
    "profile": "ac204-b4deabe-5.15.123-ab602"
  }
}
```

- 旧四包不写 `sdk`，行为不变；
- Workbench 安装时校验 `sdk.api/abi/profile/slots` 与 Foundation 能力匹配；
- `sdk` 为可选；没有 `sdk` 的能力包不能加载 native 库。

### 3.3 启动集成

- `launch.sh` 不读取第三方库列表；Foundation 的 slot 加载器通过环境/参数把**已批准库**交给原厂进程；
- 第三方库不直接进入原厂 `LD_PRELOAD` 列表；由 Foundation 的 wrapper 库统一转发（或由 Foundation 把库路径写入自己的 `LD_PRELOAD`，只允许登记过的路径）；
- 进程内不能改原厂 unit/服务；不能自行重启服务；
- 任何 slot 异常不得导致服务反复重启；Foundation 有熔断：连续失败 N 次禁用该包并记录。

### 3.4 安全边界

- 只接受签名包；未签名/签名不符拒绝加载；
- 只允许 manifest 声明的 slot 导出函数被调用；
- 拒绝越界路径、符号链接、非 root 所有者；
- slot 超时/崩溃由 wrapper 隔离（能力库在独立子进程处理重活；轻量 slot 在进程内但受时限）；
- 日志写入 `/data/local/a5-2x/logs/sdk/<id>.log`，有界轮转；
- 不允许第三方包修改 `/usr/lib/systemd`、四包清单、用户媒体；只能写自己的目录和返回 buffer。

---

## 4. 工具链与模板

新增：

```
foundation/sdk/include/a5_capability.h
foundation/sdk/templates/native-capability/
  capability.json
  manifest.json
  src/example_slot.c
  build.sh              # 调 Zig 0.16.0
  README.md
examples/example-preview-marker/   # 第一个 native 示例
```

`a5ext` 扩展：

```sh
a5ext new <id> --slot preview-frame --output mycap
a5ext build mycap --zig /path/to/zig
a5ext pack mycap --output mycap-0.1.0.tar.gz
a5ext validate/ sign / verify / plan / install-test
```

要求：

- 编译只用 Zig（当前项目固定 0.16.0），生成 ARM64 `.so`；
- 示例 `example-preview-marker`：在**取景显示副本**角落画一个 2×2 色块，不改照片/录像；用于验证 slot 生命周期、失败回退、卸载恢复；
- 不发布任何真实照片/相机 hook 实现作为示例；
- 测试可在 host 用 fake slot harness 加载 `.so`（x86/arm 均可只要本机可编译；无 Zig 时跳过并报告）。

---

## 5. Workbench 集成

- 新增 SDK 面板（可选，第二阶段）：列出已安装 SDK 能力、slot、状态、日志；
- 导入能力包沿用现有 `.tar.gz + .sig` 流程；安装时增加 `sdk` 校验；
- SDK 工具（tool API）仍通过 `a5ext` 或 Workbench 的显式“运行”按钮；
- 不在 Workbench 里提供任意 shell/代码执行；只调用已签名包声明的入口。

---

## 6. 版本与兼容

- `a5-sdk-tool/v1` 不变；
- 新增 `a5-capability-sdk/v1`，ABI `1`；
- Foundation 从 `0.5.0` 起支持 slot 加载；`0.4.x` 不加载 `sdk` 能力包；
- Workbench `1.1` 起在安装计划中校验 `sdk` 字段；
- 旧四包和旧候选不受影响；新能力包必须声明 `requires.foundation >=0.5.0`。

---

## 7. 测试与验收

必须新增：

| 测试 | 判据 |
| --- | --- |
| 编译示例 | Zig 构建出 ARM64 `.so`，导出声明的 slot 函数 |
| slot 加载 | fake Foundation 加载示例，状态显示 loaded |
| 失败回退 | 示例返回错误/超时，原厂路径不变、日志有记录 |
| 未签名拒绝 | 未签名/错签名包安装或加载被拒 |
| 未知 slot/ABI | 拒绝并给出错误 |
| 卸载 | 卸载后库消失、进程重启后不加载 |
| 预算 | 超时 slot 被熔断，不阻塞相机 |
| 旧包兼容 | 四包无 `sdk` 字段照常安装/启动 |

验收命令：

```sh
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
tools/a5ext new demo --slot preview-frame --output /tmp/demo
tools/a5ext build /tmp/demo --zig /path/to/zig
tools/a5ext pack /tmp/demo --output /tmp/demo.tar.gz
tools/a5ext validate /tmp/demo.tar.gz
```

真机验收（用户授权后）：安装示例 → 取景角标出现 → 关闭/卸载 → 角标消失且拍照/录像不受影响。

---

## 8. 实施顺序

1. **SD1**：`a5_capability.h` + 模板 + Zig 构建 + fake slot harness；
2. **SD2**：Foundation slot 加载器 + manifest 校验 + 状态/日志 + 熔断；
3. **SD3**：Workbench 安装校验 + SDK 面板（可选）；
4. **SD4**：`example-preview-marker` 实机验收（用户授权后）；
5. **SD5**：文档更新：SDK 新章节、二次开发教程、限制说明。

---

## 9. 明确不做

- 不开放任意 `LD_PRELOAD` 列表；
- 不开放任意函数偏移/符号 hook；
- 不允许第三方包修改四包清单、systemd、用户媒体；
- 不做跨机型/跨平台；
- 不把原生 hook SDK 纳入首批公开发行前验收；先完成 SD1–SD3，设备验收按用户授权安排。

---

## 10. 给实现者的检查清单

- [x] `foundation/sdk/include/a5_capability.h` 可被 C/Zig 编译
- [x] 模板可通过 `a5ext build` 生成 ARM64 `.so`
- [x] slot 加载器只加载签名、ABI/profile 匹配、已声明的 slot（离线）
- [x] 失败/超时/崩溃隔离、调用方回退且状态可读（离线；真实相机调用点/预算待 SD4）
- [x] 旧四包无感兼容（0.4 禁用；源码复建一致）
- [ ] 示例 `example-preview-marker` 可安装/卸载
- [x] SD2 测试与运行时交接文档更新（SD5 完整教程待）

## 11. SD1 当前进度（2026-11-20）

已落地：

- `foundation/sdk/include/a5_capability.h`：ABI 1、五个 slot 位、错误码、JPEG/preview/gui/geometry 结构；
- `foundation/sdk/templates/native-capability/`：source descriptor、最小 `photo-geometry` slot、Zig ARM64 `build.sh`、README；
- `tests/test_capability_sdk.py`：header 编译、template manifest、host `ctypes` fake harness、ARM64 ELF 构建（无 Zig 时跳过）。

**SD1 当时未落地**：打包、运行时、Workbench 与真机示例。SD2 的最新结果见下节；SD1 模板本身不是可安装能力包。


## 12. SD2 当前进度（2026-11-20）

**已实现并离线验证**：签名/manifest/ABI/profile/路径校验、独立受限 worker（含 constructor）、五类入口分发、预算与三次连续失败熔断、崩溃/超时即时熔断、同 boot 熔断保持、状态/有界日志；Foundation 自有 broker/C 转发接口与新 0.5 service 模板。`a5ext new/build/pack/validate/sign/verify/plan` 支持 native 包，真实 ARM64 构建和宿主动态库调用已覆盖。SD1 JPEG/preview 请求指针去掉顶层 const 以允许填写 out_size，结构布局和 ABI 1 不变。

现有四包/启动脚本/构建布局及已签候选保持原样；Foundation 0.4.x 不创建 SDK 状态、不加载 native。没有安装/唤醒实验机。新 0.5 发行包尚未生成，native install/import-test 明确拒绝。

**边界与后续必做**：SD3 注册新 Foundation 0.5 载荷、信任锚、签名归档和安装/卸载事务，兼容旧 tool 依赖，Workbench 校验；在 SD4 前接入实际管线适配器。GUI 目前仅 NULL opaque 的初始化生命周期，SD1 ABI 没有页面描述传输，新增页面/20 ms 页面回调需自有模型桥。Linux 策略/目标 libcrypto、真实预算、取景角标示例均未实机验收。隔离等待截止机制不等于硬实时或完整恶意代码沙箱。

完整合同、路径、构建与证据边界见 [NATIVE_RUNTIME.md](NATIVE_RUNTIME.md)。SD3、SD4、SD5 均未标完成；§10 的可安装示例仍未勾选。

## 13. SD3 交接合同（2026-11-20）

SD3 的安装交易/Workbench/新 Foundation 0.5 具体要求见 [SD3_TASK.md](SD3_TASK.md)。核心是：native 能力包独立账本、新 0.5 载荷与依赖升级、签名/信任锚/归档登记、安装/回退/卸载事务、Workbench 计划与 SDK 面板。SD3 未完成前 `a5ext native install/import-test` 继续拒绝，不能只开放导入按钮。


## 13. SD3 当前进度（2026-11-22）

**离线交付**：四包统一0.5.0，版本化布局仍可读取0.4历史归档；新Foundation含19个精确登记文件（native Python运行时、策略/转发两库和service），启动校验覆盖全部自有载荷。新的重建摘要为`release/native-sdk-baseline.json`，旧日常/候选摘要不改。

native改用独立`native-capabilities.json`（schema1/protocol2/root0600），四包active清单不含native。原签名归档、操作者公钥、库、账本经持久CAS事务写入，停止会话/worker后修改，再启动并校验目标与原先健康的其他包；失败/中断可回滚。既有熔断不会被自动解除，新降级拒绝提交。按包回退精确撤回无人引用的新公钥；正常卸载保留审计锚，另有显式未引用公钥删除事务。四包恢复保存/恢复native服务上下文。

`a5ext`提供fixture native install/import-test/plan/status/rollback/uninstall/recover及公钥删除、服务停止；Workbench 1.1.0-dev支持原导入/计划/应用界面与只读SDK状态/日志。新tool v1声明`>=0.4.2,<0.6.0`，example-health0.2.0；旧工具`<0.5.0`上界仍执行，四包升级不能遗留不兼容工具。

验收：主271项发现/257通过/14便携环境跳过，CLI34通过；原四包浏览器、新SDK源码/独立Workbench成品浏览器通过。签名/ABI/profile/slot/路径/权限/依赖/维护/并发/旧0.4拒绝，以及安装/卸载/四包中断恢复、双包survivor故障、公钥回退均有覆盖。具体回执由研究仓SD3证据目录维护。

**仍未验**：真实camera native入口被明确阻止；无实际JPEG/preview/GUI/a5CLI适配器、GUI页面协议、取景角标；目标Linux策略/libcrypto/时延/功耗待SD4前验证。没有访问/升级实验机或改写已签rc.5/rc.6；Lead在知识库/SDK稳定后统一重建新候选/源码快照，本轮只提供本地开发构建，不做正式签名/发布。完整操作与限制见[NATIVE_RUNTIME.md](NATIVE_RUNTIME.md)。


## 14. SD4 离线部分与新候选（2026-11-22）

新增可信Foundation C适配器、已有JPEG/显示copy边界接线（默认OFF）、typed a5CLI命令、严格自有GUI页面模型桥/20ms事件及generation+revision防旧事件、example-preview-marker基础。旧ABI1保持，新gui_model扩展须明确声明且依赖F>=0.5.1。三JPEGpacket原子回退/metadata/weak生命周期/gap尾部保护与软deadline已有离线测试；不把可信调用耗时当硬实时承诺。完整合同见[SD4_OFFLINE.md](SD4_OFFLINE.md)。

新候选目标Workbench1.1.0-rc.1、四包0.5.1，以新长期项目Ed25519身份正式签包/清单/回滚方案；默认启动离线预览，真机入口与adapter gate关闭。完整SourceZip按源码白名单生成，不含私钥/LUT/个人媒体/固件。旧rc.5/rc.6与0.5.0工件及基线冻结。

回滚按原M6四包整组恢复，保留原签名并独立验证旧key、旧release、包manifest身份/哈希/签名；先移除native，演练中断恢复与用户LUT/设置/媒体保持。macOSDeveloperID/公证、Linux策略/libcrypto、真机renderer/角标/影像/预算与开关机充电仍未验。本轮不操作实验机、不发布；SD4真机阶段不能标完成。

SD4离线/候选最终验证：主298发现/284通过/14条件跳过、CLI34；签名成品32工件/685项内容、8普通+7深度负向拒绝；SourceZip冻结4412b55且四包复建相同；候选源码执行升级/示例/按包回退/卸载/降级中断恢复与原数据保持。正式项目key_id a3c603a148bff6a7；目标/公证/公开仍未验，开关OFF。

## 15. SD4 目标测试（2026-11-22）

真机第一轮不直接打开 native adapters；先按 [SD4_TARGET_TEST.md](SD4_TARGET_TEST.md) 生成 test-only 候选，完成 0.5.1 四包迁移和 0.4 回滚，再另批启用 preview/jpeg/GUI adapter。target-test 候选不可公开发布，hardware_acceptance 保持未验。


## 15. Target-test Phase A准备（2026-11-22）

按[SD4_TARGET_TEST.md](SD4_TARGET_TEST.md)新增独立test-only候选/确认入口，版本1.1.0-target.1，渠道local-target-test、publishable:false。四包0.5.1/adaptersOFF不变；默认离线优先，不自动安装，仅在操作者明确确认后进入受限计划页。签名配置三处绑定，PhaseA禁止native/EDL/工程与局部操作；真机验收仍未做，不能标PhaseA通过。[计划](../../release/TARGET_TEST_PLAN.md)。

## 16. 离线收口合同（2026-11-23）

Phase A 真机通过后，不依赖相机的收口按 [OFFLINE_CLOSEOUT.md](OFFLINE_CLOSEOUT.md)：先补 `/data` 空间守卫，再做 Phase B preview-only signed policy/GUI renderer 边界和 `1.1.0-target.2` test-only 候选；不生成可发布候选。目标 Linux/Phase B/GUI renderer 真机验收仍未完成。
