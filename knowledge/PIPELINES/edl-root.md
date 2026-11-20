# 设备准备与恢复（EDL/9008）

本仓的“设备准备”面向**原厂/未 Root**的兼容 Action 5 Pro，目标是把机器带到可安装四包的工程 Root ADB 状态；它不是通用刷机工具，也不更改原厂固件/启动分区。

> 当前状态：主机侧后端、Workbench 页面和离线虚拟会话测试已完成；**没有在真实相机上跑过一次 9008 会话**。真机验证必须先取得设备所有者同意，并先只做只读 `status/identify`。

## 1. 链路

```
原厂普通 USB
  → identify：记录机身身份（序列号/位置）
  → 接入深刷线，进入 9008
  → unlock：单次 Sahara/Firehose 会话
  → 重启，取得工程 Root ADB
  → install：安装四包（Workbench 正常安装入口）
```

准备状态机：`identify → prepare → verify_root → install`。每一步记录在 `prepare-state.json`，`install` 只记录外部安装器回执，不自己安装包。

## 2. 用户自备材料

仓库**不附带**以下四件材料，也不提供下载：

| 文件 | 用途 |
| --- | --- |
| `devinfo_unlocked.bin` | 写入 LUN4 `devinfo`（解锁标志） |
| `abl-factory.img` | 写入活动/备用 `abl`（工程启动） |
| `userdata.img` | 写入 `userdata`（工程用户态起点；会清用户数据） |
| `prog_ufs_firehose_sm8550.elf` | Sahara 使用的签名 UFS Firehose loader |

- 材料放在 `A5_IMAGES_DIR`（Workbench 默认 `~/Library/Application Support/Action5 Workbench/Images`），逐一 SHA-256/大小校验；缺件或任一字节不符会在打开 9008 会话前拒绝。
- 材料清单绑定 profile `qcs8550_ac204` 与指定 baseline；其他固件需自备 `--manifest` 并自行确认。
- 请使用你有权使用的材料；不要从他人设备复制 userdata/备份。

## 3. 单次会话的安全顺序

`foundation/prep/edl.py`：

1. 校验材料摘要、目标身份、GPT 几何；不把分区地址写死，按本机 GPT 读。
2. 单次 9008 会话完成所有步骤；不跨会话拆开。
3. 备份：每个目标分区读两遍并逐字节比较，回执记录 `twice: true`。
4. 空写自检：真实写入前，用分区自身已有字节重写并回读，先证明 program 通路可用。
5. 写入：每次写入后立即回读并比对 SHA-256；不一致立即停止。
6. 失败：已写活动 ABL 时用备份回滚；绝不带半截状态继续。
7. 成功后正常复位，设备离开 9008；会话目录保存 `receipt.json`、备份与回读。

## 4. 恢复

`restore.py` 只从**本机 preparation session 的备份**恢复：

- 校验来源摘要、`twice` 标记和 GPT 几何一致；
- 写入顺序按已记录方案（ABL → userdata → devinfo）；
- 槽 A 若无法证明是原厂 ABL（旧会话备份等于工厂 ABL，或旧回执无工厂摘要），拒绝恢复，必须显式提供 `--abl-a PATH --abl-a-sha256 HEX`；
- 失败即停，不继续写下一项。

## 5. 依赖与入口

| 依赖 | 用途 | 缺失时 |
| --- | --- | --- |
| pyusb + libusb | USB/9008 枚举 | `UsbDependencyError`，提示安装 |
| edlclient | Sahara 上传/连接 | `EdlDependencyError` |
| adb | 准备后 Root ADB 核对 | `install` 报错，`status` 显示缺失 |

- CLI：`python3 foundation/prep/bridge.py <action> --state-dir … --images-dir …`
- Workbench：`/api/prepare` 与 `/api/prepare/{identify,unlock,restore,reset}`；页面显示材料/依赖/序列号，解锁与恢复需双重确认。
- 便携版内置 pyusb/edlclient/adb；标准宿主版需用户准备或用 `A5_EDL_PYTHON` 指向已装依赖的解释器。

<!-- CODEX-SUPPLEMENT: 补 bridge 的依赖重执行、restore 槽 A 细节、receipt 字段和 Workbench 路由错误映射 -->

## 6. 红线

- 只操作本机实验机；不碰原厂/reference 机，不写 stock 的 GPT/xbl/boot/system/super。
- 不提供工程镜像/loader/备份；不把 9008 写入包装成无风险操作。
- 真机前先跑只读 `status/identify`，确认目标身份和 GPT 后再决定是否写。

## 7. 证据

- 147 项离线测试：虚拟 Firehose/GPT、材料篡改、双读不一致、几何拒绝、回滚、状态机、CLI JSON。
- 冒烟只做过 `prepare status` 的只读 USB 枚举；**没有真实 unlock/restore**。
- 源码：[foundation/prep](../../foundation/prep/README.md) · [Workbench 设备准备](../../workbench/local-server.mjs)
