# 设备准备与恢复

此目录提供主机侧的普通 USB／9008 识别、单次 EDL 会话和启动确认。默认流程保留相机 `/data`，写入校验通过后继续核对同机 Root ADB 与四个原厂服务。真实设备操作由使用者显式发起。

| 模块 | 用途 |
| --- | --- |
| `images.py` | 必需与可选材料的大小、SHA-256、默认／完整路径就绪检查 |
| `edl.py` | Sahara 身份、GPT、两遍备份、自检、逐项写入回读和复位 |
| `boot.py` | 120 秒启动确认、同机 USB/ADB 绑定、缺失扩展的原厂启动修复 |
| `restore.py` | 带来源与摘要的恢复计划、会话回滚和显式原厂备份恢复 |
| `prepare.py` / `bridge.py` | 本地状态、排他操作锁、CLI 和 JSON 回执 |
| `fixture_bridge.py` | 仅用于明确选择的离线测试，使用生成材料与虚拟 Firehose |

ABL 处理采用两槽备份和失败时恢复所有已尝试槽的策略，活动槽没有被假定为 B。未能完整回滚时保留 loader。目标机的两段 Python 脚本通过 stdin 传送，命令行只含固定解释器参数。

## 自研路线 · 2026-12-01

`legacy-engineering` 保持默认。显式选择 `self-built-engineering-2026-12-01` 使用固定候选和 loader，拒绝外部 manifest 覆盖和 userdata。D1 从本机原始备份生成，只允许两个标志由 0 同时变为 1，保留其他字节，已解锁则跳过，异常拒绝。失败同时恢复 devinfo 和所有尝试的 ABL。旧路线继续使用原有 devinfo 文件，历史 pending-contract 描述仅适用于旧路线。

新路线启动验证严格核对 cmdline，接口 `route` 仅选择注册 ID，`usb-state` 只读分类 USB、ADB、fastboot 和授权提示。 [路线清单](manifests/self-built-engineering-2026-12-01.json) · [实施记录](../../release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)

## 材料与数据保护

ABL 和 Firehose loader 继续由用户提供，始终验证大小与固定摘要。devinfo 自生成的设备字段合同尚缺，当前默认路径需要校验过的 `devinfo_unlocked.bin` 覆盖文件。就绪状态明确返回 `devinfo_generation=pending-contract`，不得据此声称自生成已验。

默认不读取、备份、自检或写入 userdata。只有 `--include-userdata` 配合 `--confirm-userdata 相机序列号` 才进入完整路径，届时 userdata 材料必须完整匹配。当前路径需要的材料以及 devinfo 覆盖文件继续严格校验。跳过的 userdata 文件不会阻止默认流程，完整路径会校验它。Root ADB 可用时，普通 USB 的身份确认会保存已安装扩展、固定 drop-in 与启动文件的观察结果。无法读取时按未知状态保护数据。

`--skip-userdata` 显式选择默认行为。回执包括 `userdata_skipped`、`userdata.written`、`extensions_installed`、`boot_verification` 和实际执行过的 `repair`。写入的 `ok` 只表示该阶段的回读已通过，完整流程另以启动结果为准。

## 启动确认和修复

写入后由工作台调用 `verify-boot`，最长等待 120 秒。它绑定已选相机的物理 USB 身份和 ADB transport，检查 `id`、GUI、前屏 GUI、QMMF、相机服务及扩展启动文件。USB 拓扑缺失且 ADB 是通用序列号时拒绝配对。超时提示重插普通线、唤醒、选择仅充电，再重新检测，检测不重复写入。

缺少扩展 launch.sh 且遗留 Foundation 启动配置时提供修复。修复仅处理固定四个 `91-a5-foundation.conf` 和两个扩展 unit，先保存原字节与摘要，再停用并重启原厂服务。持久的 active journal 支持中断后继续 daemon-reload、服务启动和 remount ro。未知来源、校验不符、非 Root、其他相机或完整扩展均被拒绝。

## 恢复与回滚

`restore --mode session` 使用本次会话备份，包含工程引导时也可回滚。`restore --mode stock` 另需同机原始备份清单，已知工程 ABL 摘要不得标成原厂。清单由用户声明原始来源，这不构成对外部来源的加密证明。

恢复先生成计划，包含会话摘要、序列号、选定分区、来源、SHA-256 与 `plan_sha256`。只有再次确认同一摘要才写入，实际写前重新校验来源和实时 GPT。默认跳过 userdata；恢复完整 userdata 需要该会话确有对应的两遍备份及几何记录。

原厂清单示例使用本地文件路径，支持相对清单所在目录的路径。需要的三个原厂文件均来自同一台目标机。

```json
{
  "schema": 1,
  "kind": "stock-backup",
  "serial": "A1B2C3D4",
  "sources": {
    "devinfo": {"source": "original-devinfo.bin", "sha256": "填写原始文件的SHA256"},
    "abl_a": {"source": "original-abl-a.bin", "sha256": "填写原始文件的SHA256"},
    "abl_b": {"source": "original-abl-b.bin", "sha256": "填写原始文件的SHA256"}
  }
}
```

## 环境与测试

状态和会话仍由 `A5_PREP_STATE_DIR` 管理，材料目录用 `A5_IMAGES_DIR`。实际 EDL 需本机 PyUSB／libusb、edlclient，工程连接检查需 adb，替代 Python 环境可用 `A5_EDL_PYTHON` 指定。CLI 的 `reset` 只归档并清空本机进度。

离线测试从项目根目录运行。浏览器模拟必须显式使用 `--fixture` 与 `--prep-fixture`，不枚举真实 USB、不调用 adb。 [工作台实施说明](../../release/WORKBENCH_EDL_SAFE_FLOW_IMPLEMENTATION.md)

```sh
PYTHONPATH=tests python3 -B -m unittest tests.test_prep_edl tests.test_prep_bridge tests.test_prep_restore tests.test_prep_images tests.test_prep_boot
A5_PLAYWRIGHT=/本机/playwright-core/index.mjs node tests/workbench_edl_browser.mjs
```
