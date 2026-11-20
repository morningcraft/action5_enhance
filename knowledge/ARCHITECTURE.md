# 系统与包架构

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

- 原厂 unit 文件不改；安装器只写 `usr/lib/systemd/system/*.service.d/91-a5-foundation.conf`，把 `ExecStart` 换成 `/bin/sh /data/local/a5-2x/foundation/launch.sh <role>`，清除原厂 `LD_PRELOAD`，并加 `Wants/After=a5-foundation.service`。
- `launch.sh` 按角色 `qmmf/camera/gui/subgui` 选择注入库，然后 `exec` 原厂二进制；原厂可执行文件与库不修改。
- `boot.py` 在每个相机服务启动前校验：
  - `active-packages.json` 的协议/profile/包清单；
  - 包声明文件的 owner、mode、SHA-256；
  - profile 里的原厂 ABI pin 与 vendor 符号链接；
  - 通过后才发布 `foundation-status.json`、启用共用 GUI 场景库。
- 启动文件与包清单的细节由 Codex 复核补充。

<!-- CODEX-SUPPLEMENT: 补 active-packages.json/manifest 字段、drop-in 完整字段、boot.py 失败分支和 warm reload 启动上下文 -->

## 3. 进程与注入边界

| 进程 | 注入库（照片能力开启时） | 作用 |
| --- | --- | --- |
| `qmmf-server` | `liba5_2x_native.so` | 在原厂 JPEG 节点只读观察，复制 NV12 帧并写 `pending.job`；不改原厂图/格式/buffer |
| `dji_camera3` | `liba5_2x_camera.so` | JPEG 返回回调、几何裁切、CPU LUT 编码、EXIF/XMP、DNG 预览修正、取景 viewport 裁切、实时 LUT 显示处理 |
| `dji_gui_on_disp0/1` | `liba5_2x_gui.so` | LUT 菜单页/字体、快切触控、工程界面、HUD/UI 场景与电源事件 |
| 宿主 | Workbench / `a5ext` | 不发原生 hook；只做计划、事务、SDK 工具的显式运行 |

- 能力关闭或文件缺失时，`launch.sh` 退回原厂路径；不把“已安装”当成“已启用”。
- 注入库失败必须回退原厂行为（返回原 sample/buffer、静默降级），不能阻塞相机服务。
- 现有 SDK 的 native slot 计划是**未来接口**，当前四包仍走内部实现；不要把计划写成已实现。见 [SDK 计划](../foundation/sdk/PLAN.md)。

<!-- CODEX-SUPPLEMENT: 补每个 .so 的具体导出/拦截点、调用点范围和失败回退分支 -->

## 4. 运行期路径

| 路径 | 内容 |
| --- | --- |
| `/data/local/a5-2x/active-packages.json` | 已安装/启用包清单（协议 2、版本、文件、feature） |
| `/data/local/a5-2x/foundation-status.json` | boot 校验后的发布状态 |
| `/data/local/a5-2x/photo-features` | 照片能力 feature 位 |
| `/data/local/a5-2x/photo-lut.setting` | 当前 LUT id + 浓度 |
| `/data/local/a5-2x/lut-catalog.json`/`.bin` | LUT 目录与缓存 |
| `/run/a5-2x/enabled` | 本轮启动是否启用扩展 |
| `/run/a5-2x/pending.job` | qmmf→camera 的拍摄任务 |
| `/run/a5-2x/eligible`/`photo-crop.supported` | 当前拍照条件门 |
| `/run/a5-2x/ui-scene.notify` | GUI 场景采集请求/回执 |
| SDK | `/data/local/a5-2x/sdk/<id>/`、`/run/a5-2x/sdk/<id>/last-result.json` |

所有目录只允许包清单声明过的文件；第三方 SDK 工具使用独立命名空间，不写四包清单。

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

<!-- CODEX-SUPPLEMENT: 补事务 scope 字段、warm reload 启动上下文、依赖回退规则和失败回退证据 -->

## 6. 信任与限制

- 只支持本 profile；未知固件/ABI 拒绝安装或启动。
- 原厂二进制、固件、loader、工程镜像、LUT 资源不随仓库分发。
- 私有 ABI 与 GPL 的组合许可仍需逐组件复核；当前候选不是正式发布。
- 单台实验机、macOS 宿主、协议 2；不外推跨机/跨平台。

## 7. 相关入口

[Foundation boot](../foundation/runtime/boot.py) · [launch.sh](../foundation/runtime/launch.sh) · [文件事务](../foundation/host/file_transaction.py) · [照片管线](PIPELINES/camera-photo.md) · [取景管线](PIPELINES/camera-preview.md) · [设备准备](PIPELINES/edl-root.md) · [证据摘要](EVIDENCE/README.md)
