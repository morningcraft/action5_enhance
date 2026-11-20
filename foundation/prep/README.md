# 设备准备与恢复（host 侧）

本目录是 Action 5 Pro 9008/EDL 解锁、工程准备与恢复的**主机侧后端库与 CLI**，由旧工作区的硬件验证实现迁入。它只负责主机侧逻辑：不包含网页 UI、不依赖旧工作台实现，也不内置任何镜像。

## 模块

| 模块 | 职责 |
| --- | --- |
| `usb_devices.py` | 普通 USB / 9008 发现、模式分类、单机唯一性、Root ADB 目标、macOS 位置富化 |
| `edl.py` | 单次 Sahara/Firehose 会话：GPT 校验、读两遍备份、空写自检、写入并逐段回读、失败回滚、正常复位 |
| `restore.py` | 按本机 preparation session 的备份恢复 devinfo / ABL / userdata |
| `prepare.py` | `identify → prepare → verify_root → install` 状态机；`install` 只接受外部回调/JSON |
| `images.py` | 用户自备四件材料的定位与 SHA-256 校验 |
| `bridge.py` | CLI 与 Workbench API 入口：`status/identify/unlock/install/restore/reset`，单个 JSON 输出 |

模块名为 `usb_devices.py` 而不是 `usb.py`：`bridge.py` 会把本目录加入 `sys.path`，若文件名叫
`usb` 会遮蔽真正的 PyUSB 包（旧实现同样用 `a5_usb.py` 避免该冲突）。

## 红线

- **单会话**：一次 9008 会话完成全部校验与写入；复位后设备离开 9008，需重新接深刷线。
- **写前校验**：材料 SHA-256、会话备份摘要、GPT 几何、目标身份全部通过后才开始第一次真实写入。
- **读两遍**：每个备份分区读两次并逐字节比较，回执记录 `twice: true`。
- **空写自检**：真实写入前，用分区自身已有字节重写并回读，先证明 program 通路可用。
- **逐段回读**：每次写入后立即回读并比对 SHA-256；不一致即停止。
- **原厂恢复**：只从本机 session 备份恢复；槽 A 无法证明是原厂镜像时拒绝恢复，要求显式提供。
- **失败不继续**：任何一步失败立即停止；已写活动 ABL 时用备份回滚，绝不带着半截状态继续。
- **不内置素材**：仓库不附带工程镜像、ABL、userdata 或 Firehose loader；只保留清单中的摘要。

## 依赖

主机侧只需要 Python 3.10+ 标准库即可导入本目录并运行离线测试。真实设备操作还需要：

| 依赖 | 用途 | 缺失时 |
| --- | --- | --- |
| `pyusb` + libusb | USB/9008 枚举 | `UsbDependencyError`，提示 `pip install pyusb` |
| `edlclient` | Sahara 上传与连接封装 | `EdlDependencyError`，提示 `pip install edlclient` |
| `adb` | 已准备设备的 Root ADB 核对 | `status` 中 `dependencies.adb=false`，`install` 报错 |

若某个解释器已装好依赖，可用 `A5_EDL_PYTHON=/path/to/python` 让 CLI 自动切换过去。
可用 `python3 foundation/prep/bridge.py status` 查看三项依赖探测结果。

## 用户自备材料

准备会话需要用户自己持有的四个文件，放在 `A5_IMAGES_DIR`：

| 文件名 | 内容 | 目标 |
| --- | --- | --- |
| `devinfo_unlocked.bin` | 解锁后的 devinfo（1 扇区） | LUN 4 `devinfo` |
| `abl-factory.img` | 工厂 ABL（256 扇区） | LUN 4 `abl_a`/`abl_b` |
| `userdata.img` | 工程 userdata（25472 扇区） | LUN 0 `userdata` |
| `prog_ufs_firehose_sm8550.elf` | 签名 UFS Firehose loader | Sahara 上传 |

文件由用户按自己设备的授权渠道取得；本仓库只保存 `images.DEFAULT_MANIFEST` 中的摘要与
扇区数，用于拒绝缺失、截断或被替换的材料。材料集绑定机型 `qcs8550_ac204`；其他机型/固件
版本应使用带 `--manifest` 的自备清单，并由使用者自行确认。

材料不完整或任一字节不符时，`unlock` 会在打开 9008 会话**之前**拒绝执行。

## 环境变量

| 变量 | 含义 |
| --- | --- |
| `A5_IMAGES_DIR` | 四件材料所在目录（`--images-dir` 等价） |
| `A5_PREP_STATE_DIR` | 状态与会话根目录（默认 macOS `~/Library/Application Support/Action5 Prep`，Linux `$XDG_STATE_HOME/action5-prep`） |
| `A5_PREP_PROFILE` | 覆盖 `foundation/runtime/profile.json` 的 profile 路径 |
| `A5_PREP_MANIFEST` | 覆盖材料清单 JSON 路径 |
| `A5_EDL_PYTHON` | 已安装 PyUSB/edlclient 的解释器；CLI 检测到缺依赖时自动切换 |
| `A5_PREP_REEXEC` | 内部使用，防止重复切换解释器 |

状态目录结构：

```
<state-root>/prepare-state.json         # 当前进度（identify/prepare/verify_root/install）
<state-root>/state-history/             # reset 时归档的旧进度
<state-root>/sessions/prepare-<time>/   # 一次准备会话：receipt.json + 备份 + 回读
<state-root>/sessions/restore-<time>/   # 一次恢复会话
```

## CLI

```sh
python3 foundation/prep/bridge.py status
python3 foundation/prep/bridge.py identify
A5_IMAGES_DIR=/path/to/materials python3 foundation/prep/bridge.py unlock
python3 foundation/prep/bridge.py install --receipt /path/to/installer-receipt.json
python3 foundation/prep/bridge.py restore --session <prep-session> --abl-a <原厂槽A> \
        --abl-a-sha256 <sha256> --yes
python3 foundation/prep/bridge.py reset
```

- 所有子命令只输出**一个 JSON 对象**；失败时 `{"ok": false, "error": ...}` 且退出码 1。
- `restore` 默认只打印计划，必须显式 `--yes` 才写入。
- `install` 不安装任何东西：它先核对 Root ADB，再把外部安装器给出的 JSON 回执记进状态机。
  后续 Workbench API 可直接调用 `bridge.command_install(receipt_path=...)`。
- `unlock`/`restore` 支持 `--no-reset` 仅用于调试，会把加载器留在运行状态。

## 状态机

```
identify  普通 USB 模式唯一序列号        ── 需要普通 USB 单机
prepare   单次 9008 会话（备份+写入）    ── 需要 identify、材料校验、9008 单机
verify_root  Root ADB 目标（uid=0）      ── 需要 prepare、已准备的相机
install   记录外部安装器 JSON 回执       ── 需要 verify_root
```

步骤顺序、相机序列号一致性由 `prepare.record` 强制；`reset` 只清进度，不碰相机。

## 离线测试

测试不依赖真实 USB、相机或私有备份：虚拟 Firehose/GPT fixture 在 `tests/prep_support.py`，
会话在内存虚拟设备上完整排练（含失败回滚）。在仓库根目录运行：

```sh
# 只跑本目录相关用例（不需要 Zig）
python3 -B -m unittest discover -s tests -p 'test_prep_*.py' -v

# 全仓验收（构建类测试需要 Zig 0.16.0，见仓库根 README）
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
```

测试还包含一条隐私约束：`foundation/prep/` 下不得出现旧机序列号、旧证据/备份路径、
旧工作台实现依赖或任何二进制素材。

## 已知缺口

- 没有网页 UI；Workbench 的页面接入由前端负责，API 直接调用 `bridge.command_*`。
- 未在真实 9008 设备上复跑迁移后的代码；本次只做离线库、CLI 与虚拟会话排练。
- `restore` 需要 Firehose loader 与（必要时）原厂槽 A 镜像及其 SHA-256；没有内置默认备份。
- 材料清单绑定当前 profile 机型与固件基线；跨固件使用需自备并核对清单。
- 依赖 PyUSB/edlclient 的真实枚举路径未本次验证；缺失依赖时只保证清晰报错。
