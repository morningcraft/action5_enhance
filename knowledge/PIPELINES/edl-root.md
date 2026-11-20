# 设备准备与恢复（EDL/9008）

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

本仓的“设备准备”面向**原厂/未 Root**的兼容 Action 5 Pro，目标是把机器带到可安装四包的工程 Root ADB 状态；它不是通用刷机工具；解锁/恢复会实际写devinfo、ABL以及选择的userdata分区；不能写成不改引导的只读准备。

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
- 材料清单绑定 profile `qcs8550_ac204` 与指定 baseline；替换材料manifest不等于其他固件/机型已获支持或通过验收。
- 请使用你有权使用的材料；不要从他人设备复制 userdata/备份。

## 3. 单次会话的安全顺序

`foundation/prep/edl.py`：

1. 校验材料摘要、目标身份、GPT 几何；不把分区地址写死，按本机 GPT 读。
2. 单次 9008 会话完成所有步骤；不跨会话拆开。
3. 备份：每个目标分区读两遍并逐字节比较，回执记录 `twice: true`。
4. 空写自检：真实写入前，用分区自身已有字节重写并回读，先证明 program 通路可用。
5. 写入：每次写入后立即回读并比对 SHA-256；不一致立即停止。
6. 失败：已写活动ABL时在明确错误分支尝试其备份回滚；不能推定devinfo/userdata也全部撤回，或硬杀进程后finally必执行。
7. 成功后正常复位，设备离开 9008；会话目录保存 `receipt.json`、备份与回读。

## 4. 恢复

`restore.py` 只从**本机 preparation session 的备份**恢复：

- 校验来源摘要、`twice` 标记和 GPT 几何一致；
- 当前run_restore的实际写入顺序是devinfo → abl_a → abl_b → userdata（可显式跳过userdata）；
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

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

## 源码复核：状态机与回执不是安全保证的替身

ensure_runtime仅在当前解释器缺pyusb、存在有效A5_EDL_PYTHON且未设置A5_PREP_REEXEC时重执行一次；它不会替用户下载依赖，也不从解释器存在推断libusb/EDL可用。便携运行时依赖探测通过仍只是宿主检查。

restore load_plan要求本会话双读标记、摘要/长度/几何吻合。若槽A备份等同工程ABL，或旧会话未记录工程材料abl-factory的摘要，不能当原厂备份恢复；必须由操作者提供该机真正原厂槽A镜像及摘要。准备材料名为abl-factory.img但它是工程ABL；文件大小/摘要吻合不等于来源已经得到独立厂商证明。执行再次现读GPT对比，遇错停后续写；已经写入的阶段不会因为Python异常而原子撤销。

解锁/恢复receipt记录schema、目标、sources/backups摘要、current/writes、stage时间、Sahara/configure、reset_ack或reset_skipped及ok/error。状态机另存identify/prepare/verify_root/install；install要求操作者提供外部安装JSON回执，核对Root后登记verify_root/install；bridge本身不调用四包安装器，不是unlock命令自动装四包。

Workbench unlock核对已记录身份和两份确认输入，restore提交须RESTORE确认；请求都受本地会话令牌/来源检查。桥接错误JSON转换成HTTP400；写操作互斥冲突是409，不能把400直接解释成已写或未写；写到哪须查该session的stages/writes，不能依HTTP码猜。只读/普通操作超时30秒，真实unlock/restore提交300秒，输出有上限；这些是宿主实现上限，不是实机完成时间承诺。

本仓新后端没有真实9008会话。旧操作者EDL实验、虚拟Firehose测试和新rc.6实现是三种证据。 [桥接](../../foundation/prep/bridge.py) · [恢复](../../foundation/prep/restore.py) · [路由](../../workbench/local-server.mjs) · [离线用例](../../tests/test_prep_bridge.py)

## 6. 红线

- 只操作本机实验机；不碰原厂/reference 机，不写 stock 的 GPT/xbl/boot/system/super。
- 不提供工程镜像/loader/备份；不把 9008 写入包装成无风险操作。
- 真机前先跑只读 `status/identify`，确认目标身份和 GPT 后再决定是否写。

## 7. 证据

- 147 项离线测试：虚拟 Firehose/GPT、材料篡改、双读不一致、几何拒绝、回滚、状态机、CLI JSON。
- 冒烟只做过 `prepare status` 的只读 USB 枚举；**没有真实 unlock/restore**。
- 源码：[foundation/prep](../../foundation/prep/README.md) · [Workbench 设备准备](../../workbench/local-server.mjs)
