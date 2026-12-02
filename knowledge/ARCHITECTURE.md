# 系统与包架构

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

适用 profile：`ac204-b4deabe-5.15.123-ab602`（Action 5 Pro，aarch64，Linux `5.15.123-ab602`，systemd）。本文描述**当前已实现**的包与运行时结构；未验证的推断单独标注。

## 1. 两层：宿主 Workbench + 机内四包

| 层 | 组件 | 职责 |
| --- | --- | --- |
| 宿主 | Workbench | 网页 UI、USB/ADB、9008/EDL 设备准备、包导入/验签、安装计划、按包回退/卸载/中断恢复 |
| 机内 | Foundation | 启动分发、原厂文件 pin 校验、共用 GUI 场景、a5CLI/能力包的安装基础 |
| 机内 | a5CLI | 设备状态、双屏诊断、现场截图、触控/录制/电源命令 |
| 机内 | photo-enhance | 照片 LUT、实时取景 LUT、快切、2x、1:1/2.39:1、JPEG+RAW |
| 机内 | devtools-ui | 可选 FactoryMode/调试页 |

四包均为协议 2、独立版本、独立签名；Workbench 只安装签名有效且 profile 匹配的包。包与版本基线见 [README](README.md)。

## 2. 启动链与 systemd 集成

```
systemd
 ├─ a5-foundation.service (oneshot)
 │    └─ /usr/bin/python3 -B /data/local/a5-2x/foundation/boot.py
 ├─ dji_camera3.service ── drop-in 91-a5-foundation.conf
 ├─ qmmf-server.service ─ drop-in 91-a5-foundation.conf
 ├─ gui.service ───────── drop-in 91-a5-foundation.conf
 ├─ sub_gui.service ───── drop-in 91-a5-foundation.conf
 └─ a5-photo-watch.service
      └─ guard.py --boot（健康、目录扫描、有限恢复）
```

- 原厂 unit 文件不改；安装器持久写入自身单元及 `usr/lib/systemd/system/*.service.d/91-a5-foundation.conf`，把 `ExecStart` 换成 `/bin/sh /data/local/a5-2x/foundation/launch.sh <role>`，清除原厂 `LD_PRELOAD`，并加 `Wants/After=a5-foundation.service`。
- `launch.sh` 按角色 `qmmf/camera/gui/subgui` 选择注入库，然后 `exec` 原厂二进制；原厂可执行文件与库不修改。
- `boot.py` 在Foundation oneshot启动时校验；这不是每个原厂服务各跑一次校验：
  - `active-packages.json` 的协议/profile/包清单；
  - 包声明文件的 owner、mode、SHA-256；
  - profile 里的原厂 ABI pin 与 vendor 符号链接；
  - 通过后才发布 `foundation-status.json`、发布共用GUI场景启用标记（不表示已实际加载）。
- 启动文件与包清单的细节由 Codex 复核补充。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：active-packages顶层为protocol/profile/packages，mode0600；manifest为schema/channel/id/kind/version/protocol/profile/requires/files。原厂unit不改，drop-in清LD_PRELOAD、重设ExecStart并声明Wants/After；Wants不是Requires，不能推定Foundation失败会阻止所有原厂服务启动。sub_gui还Wants a5-photo-watch。

boot先删除旧enabled/状态/scene/devtools标记，再校验文件owner/mode/hash及ABI/alias；验证失败以Foundation inactive退出，不发布成功状态。正常冷启动与安装器临时99入口分别见[启动管线](PIPELINES/boot-systemd.md)与[生命周期](CAPABILITIES/package-lifecycle.md)。

## 3. 进程与注入边界

| 进程 | 注入库（照片能力开启时） | 作用 |
| --- | --- | --- |
| `qmmf-server` | `liba5_2x_native.so` | 在原厂 JPEG 节点只读观察，复制 NV12 帧并写 `pending.job`；不改原厂图/格式/buffer |
| `dji_camera3` | `liba5_2x_camera.so` | JPEG 返回回调、几何裁切、CPU LUT 编码、EXIF/XMP、DNG 预览修正、取景 viewport 裁切、实时 LUT 显示处理 |
| `dji_gui_on_disp0/1` | `liba5_2x_gui.so` | LUT 菜单页/字体、快切触控、工程界面、HUD/UI 场景与电源事件 |
| 宿主 | Workbench / `a5ext` | 不发原生 hook；只做计划、事务、SDK 工具的显式运行 |

- `launch.sh`按运行标记选择库；boot校验先清理旧标记，失败时不发布ready。缺文件/启动失败仍要以实际健康和恢复回执判断，不能只凭包已安装就说已生效。
- 调色/几何处理的明确失败分支退回原sample/buffer；不能推广成所有动态链接/ABI或进程错误都能继续运行。基础符号缺失可能是不可恢复的适配错误，未知profile必须拒绝。
- 现有 SDK 的 native slot 计划是**未来接口**，当前四包仍走内部实现；不要把计划写成已实现。见 [SDK 计划](../foundation/sdk/PLAN.md)。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：native库对JPEGEncNode四个已验虚表字节偏移作进程内替换，读取原请求但不改源像素；camera库在gst_sample_get_buffer的指定libgst调用域进入JPEG返回，并另有writer/显示hook。GUI共用门按有效提供者加载工程包。具体调用域、packet和失败上限见[照片](PIPELINES/camera-photo.md)、[媒体](PIPELINES/media-write.md)、[取景](PIPELINES/camera-preview.md)。这些不是未来SDK slots。

## 4. 运行期路径

| 路径 | 内容 |
| --- | --- |
| `/data/local/a5-2x/active-packages.json` | 已安装/启用包清单（protocol/profile/packages与完整包manifest；feature另存文件） |
| `/run/a5-2x/foundation-status.json` | boot 校验后的发布状态 |
| `/data/local/a5-2x/photo-features` | 照片能力 feature 位 |
| `/data/local/a5-2x/photo-lut.setting` | 当前 LUT id + 浓度 |
| `/data/local/a5-2x/lut-catalog.json`/`.bin` | LUT 目录与缓存 |
| `/run/a5-2x/enabled` | 本轮启动是否启用扩展 |
| `/run/a5-2x/pending.job` | qmmf→camera 的拍摄任务 |
| `/run/a5-2x/eligible`/`photo-crop.supported` | 当前拍照条件门 |
| `/run/a5-2x/ui-scene.notify` | GUI 场景采集请求/回执 |
| SDK | `/data/local/a5-2x/sdk/<id>/`、`/run/a5-2x/sdk/<id>/last-result.json` |

安装事务只写登记范围中的包文件；用户设置/LUT、易失运行事实与SDK工具是不同拥有域，不要求每个运行期文件都塞进包manifest。SDK工具使用独立命名空间，不写四包清单。

## 5. 安装、回退与恢复

```
Workbench 计划 (plan)
  → 校验包签名/profile/依赖
  → 文件事务：快照 → 写入 → 回读 SHA-256
  → 设备端启动校验 / 服务重载（只有正常空闲、双屏亮时）
  → 健康检查
  → committed / 失败回退
```

- 事务按包 scope 执行；能力包回退只动自己，Foundation 有依赖时先处理依赖。
- 中断恢复读取该次事务日志；不盲目重复安装。
- `warm reload` 只用于服务重载，不是关机/充电启动路径；其凭据绑定同 boot/PID/nonce 和短时限。详细字段与失败边界由 Codex 补。
- 原厂 `Restart`/AOD/充电启动逻辑保留下；扩展不长期持有防休眠锁。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码/离线/同机复核**：scope是Transaction.allowed，不是manifest字段；备份的before/after pin、CAS、服务静止和commit健康判据共同形成可回退事务，不是跨文件瞬时原子提交。回退恢复所选包历史快照，合成清单后重查依赖；不覆盖无关包或用户资源。临时启动意图75秒、进程lease约20秒，先核实际入口和原厂延迟回执，再观测8秒；中断恢复绑定同boot/快照/nonce。E08未做硬断电。详见[生命周期](CAPABILITIES/package-lifecycle.md)。

## 6. 信任与限制

- 只支持本 profile；未知固件/ABI 拒绝安装或启动。
- 原厂二进制、固件、loader、工程镜像、LUT 资源不随仓库分发。
- 私有 ABI 与 GPL 的组合许可仍需逐组件复核；当前候选不是正式发布。
- 单台实验机、macOS 宿主、协议 2；不外推跨机/跨平台。

## 7. 相关入口

[Foundation boot](../foundation/runtime/boot.py) · [launch.sh](../foundation/runtime/launch.sh) · [文件事务](../foundation/host/file_transaction.py) · [照片管线](PIPELINES/camera-photo.md) · [取景管线](PIPELINES/camera-preview.md) · [设备准备](PIPELINES/edl-root.md) · [证据摘要](EVIDENCE/README.md)
