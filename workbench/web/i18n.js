// Workbench UI language: browser/system language by default, with a persisted
// Chinese/English toggle.  This module translates both the static shell and
// dynamically inserted Chinese text through a MutationObserver, so app.js
// does not need a second rendering path.
const STORAGE_KEY = "a5-workbench-lang";

const EN = {
  "工作台": "Workbench",
  "跳到主要内容": "Skip to main content",
  "工作台首页": "Workbench home",
  "Action 5 工作台首页": "Action 5 Workbench home",
  "设备连接状态": "Device connection status",
  "正在读取设备": "Reading device",
  "当前准备状态": "Preparation status",
  "正在读取设备准备状态…": "Reading device preparation status…",
  "详情": "Details",
  "导出诊断": "Export diagnostics",
  "刷新状态": "Refresh status",
  "正在处理能力包…": "Processing capability package…",
  "请不要拔线或关机。": "Do not unplug or power off the camera.",
  "序列号": "Serial number",
  "本地工作台": "Local workbench",
  "相机工作台": "Camera workbench",
  "刷机、解锁、扩展包安装。先看当前状态，再做下一步。": "Flashing, unlocking and extension package installation. Check the current state first, then take the next step.",
  "操作流程": "Workflow",
  "连接相机": "Connect camera",
  "普通 USB 或 9008": "Normal USB or 9008",
  "备份并解锁": "Back up and unlock",
  "保留数据": "Keep data",
  "启动验收": "Boot verification",
  "工作模式": "Work mode",
  "设备状态": "Device status",
  "扩展包": "Extensions",
  "公开发布边界": "Public release boundary",
  "技术预览": "Technical preview",
  "面向已准备/已 Root 的 Action 5 Pro；只支持已记录机型与固件。操作前请阅读支持范围和恢复说明。": "For prepared/Rooted Action 5 Pro only; only recorded models and firmware are supported. Read the support scope and recovery/data-safety notes before operating.",
  "刷机与解锁": "Flash and unlock",
  "设备准备": "Device preparation",
  "默认保留 /data 与扩展配置。写入成功后还需要启动验收。": "Keeps /data and extension configuration by default. Boot verification is still required after a successful write.",
  "刷新": "Refresh",
  "写入后的操作步骤": "Steps after writing",
  "写入完成后的操作": "What to do after flashing",
  "备份并解锁相机": "Back up and unlock camera",
  "重新检测启动状态": "Re-check boot status",
  "只读：读取 GPT 并备份 ABL/devinfo，用于核对分区几何与当前镜像；不会写入任何分区。": "Read-only: reads GPT and backs up ABL/devinfo to verify partition geometry and current images; writes no partition.",
  "读取并备份（只读）": "Read and back up (read-only)",
  "验证 Root：通过 USB ADB 执行只读命令（id / cmdline / 服务状态），不会改动相机。": "Verify Root: runs read-only USB ADB commands (id / cmdline / service state); does not modify the camera.",
  "验证 Root 状态": "Verify Root status",
  "写入：先备份 ABL/devinfo，生成解锁 devinfo，并把候选工程 ABL 写入需要更新的槽；每次写入都回读校验，失败自动回滚。不会写 userdata。": "Write: backs up ABL/devinfo, generates unlock devinfo and writes the candidate engineering ABL to the required slot; every write is read back and verified, with automatic rollback on failure. userdata is not written.",
  "写入解锁并重启（CP4）": "Write unlock and reboot (CP4)",
  "诊断信息": "Diagnostics",
  "路径、版本、SHA-256 与操作回执": "Paths, versions, SHA-256 and operation receipts",
  "准备路线": "Preparation route",
  "仅用于开发/恢复；普通用户保持默认即可。": "For development/recovery only; normal users should keep the default.",
  "本次准备与启动证据": "Preparation and boot evidence",
  "尚无写入回执。": "No write receipt yet.",
  "在普通 USB 下重新绑定相机（可选）": "Re-bind camera in normal USB mode (optional)",
  "复制诊断信息": "Copy diagnostics",
  "更多操作": "More actions",
  "恢复": "Recovery",
  "恢复原厂或回滚本次准备": "Restore stock or roll back this preparation",
  "支持与边界": "Support and boundaries",
  "边界": "Boundaries",
  "支持范围": "Support scope",
  "已记录固件 profile。非官方工具，不承诺跨机型、跨固件或全部拍摄模式。": "Recorded firmware profiles only. Unofficial tool; no guarantee across models, firmware or all shooting modes.",
  "恢复与数据安全": "Recovery and data safety",
  "工程准备默认保留 userdata；诊断文件只在本机生成，不自动上传。异常时先保留回执，不要重复提交。": "Engineering preparation keeps userdata by default; diagnostics are generated locally and never uploaded automatically. Preserve receipts on errors and do not resubmit the same operation repeatedly.",
  "操作原则": "Operating principles",
  "先备份，再写入": "Back up before writing",
  "确认目标是这台 Action 5 Pro。": "Confirm the target is this Action 5 Pro.",
  "写入前自动备份，失败不会留下半写状态。": "Automatically backs up before writing; failures do not leave a half-written state.",
  "写入后必须完成启动验收。": "Boot verification is mandatory after writing.",
  "需要先完成解锁": "Unlock required first",
  "这台相机还没有 Root ADB": "This camera does not have Root ADB yet",
  "扩展包安装要求相机已经完成刷机、解锁并通过启动验收。先回到“刷机与解锁”。": "Extension installation requires a flashed, unlocked camera with a passed boot verification. Go back to Flash and unlock first.",
  "去刷机与解锁": "Go to Flash and unlock",
  "扩展包页 USB 连接提示": "Extension page USB connection hint",
  "刷新后没有连接？": "No connection after refresh?",
  "重新插拔 USB 数据线，并在相机 USB 菜单选择“仅充电”，再点“刷新状态”；不要据此判断系统未启动。": "Replug the USB cable, choose Charge only in the camera USB menu, then press Refresh status. Do not infer that the system failed to boot from this alone.",
  "安装、卸载或回退后，相机会重启。页面会自动等待相机重新连接；通常需要 10–60 秒。若相机已进入系统但仍未连接，请拔掉 USB 线重新插入，并在相机 USB 菜单选择“仅充电”。不要重复点击操作。": "The camera reboots after install, uninstall or rollback. The page waits for it to reconnect, usually within 10–60 seconds. If it has booted but is still not connected, replug the USB cable and choose Charge only in the camera USB menu. Do not repeatedly click the operation.",
  "安装与回退": "Install and rollback",
  "选择要安装、更新或维护的能力包（本地与在线）。安装、卸载和回退都会先显示方案，再等待你确认。": "Choose capability packages to install, update or maintain (local and online). Install, uninstall and rollback show a plan and wait for confirmation.",
  "选择要管理的内容": "Choose what to manage",
  "在线能力包": "Online capability packages",
  "版本目录": "Version catalog",
  "GitHub 版本目录": "GitHub version catalog",
  "0.5.1 技术预览": "0.5.1 Technical preview",
  "0.5.2.1 技术预览": "0.5.2.1 Technical preview",
  "检查更新": "Check for updates",
  "尚未检查在线目录。": "Online catalog not checked yet.",
  "能力包（离线 SDK）": "Capability packages (offline SDK)",
  "仅显示本机导入、验证和运行时状态；不代表真实相机管线能力。": "Shows only local import, verification and runtime state; does not represent real camera pipeline capability.",
  "安装列表中勾选的能力包": "Install the checked packages",
  "安装所选项": "Install selected",
  "卸载列表中勾选的已安装能力包": "Uninstall checked installed packages",
  "卸载所选项": "Uninstall selected",
  "回退到所选能力包上一次已安装版本；卸载后不能回退": "Roll back to the previous installed version of the selected package; rollback is unavailable after uninstall",
  "回退到上次版本": "Roll back to previous version",
  "一次生成卸载全部已安装扩展的方案": "Generate a plan to uninstall all installed extensions",
  "清理全部扩展": "Remove all extensions",
  "恢复中断操作": "Recover interrupted operation",
  "这些按钮只作用于列表中勾选的能力包。回退是恢复到该包上一次安装的版本；只要历史上存在安装/卸载记录就可以尝试。没有历史时会给出明确提示，不是静默无反应。": "These buttons apply only to checked packages. Rollback restores the previous installed version and is available when install/uninstall history exists. A missing history produces a clear message, not silence.",
  "本地文件": "Local files",
  "导入可选能力": "Import optional capability",
  "用于导入单独下载的扩展包（.tar.gz + .sig）。导入只是加入列表，勾选后再点“安装所选项”，不会立即安装。": "Import a separately downloaded extension (.tar.gz + .sig). Import only adds it to the list; check it and click Install selected to install.",
  "能力包（.tar.gz）": "Capability package (.tar.gz)",
  "签名（.sig）": "Signature (.sig)",
  "验证并导入": "Verify and import",
  "本机运行 · 不上传设备数据": "Runs locally · no device data upload",
  "退出工作台": "Quit Workbench",
  "确认操作": "Confirm operation",
  "取消": "Cancel",
  "确认": "Confirm",
  "中文": "Chinese",
  "English": "English",
  "切换语言": "Switch language",
  "设备准备工具不可用：": "Device preparation tool unavailable: ",
  "在线目录不可用": "Online catalog unavailable",
  "在线目录不可用：": "Online catalog unavailable: ",
  "本地包仍可使用。": "Local packages remain available.",
  "检查中…": "Checking…",
  "正在从 GitHub 读取签名目录…": "Reading signed catalog…",
  "正在读取签名目录…": "Reading signed catalog…",
  "正在读取本地目录缓存…": "Reading local catalog cache…",
  "在线目录": "Online catalog",
  "来源 ": "Source ",
  "在线版本": "Online version",
  "本机 ": "Local ",
  "下载中…": "Downloading…",
  "下载并导入": "Download and import",
  "已下载并导入 ": "Downloaded and imported ",
  "；请在列表中勾选后安装。": "; tick it in the list, then install.",
  "在线能力包导入失败：": "Online package import failed: ",
  "本地已是最新": "Local is up to date",
  "发现 ": "Found ",
  "个更新": " updates",
  "在线目录不可用：": "Online catalog unavailable: ",
  "本地包仍可使用。": "Local packages remain available.",
  "正在读取设备准备状态…": "Reading device preparation status…",
  "等待相机连接": "Waiting for camera",
  "已连接": "Connected",
  "未连接": "Not connected",
  "未检测": "Not detected",
  "普通 USB": "Normal USB",
  "多台设备": "Multiple devices",
  "相机已 Root": "Camera Rooted",
  "等待 USB 授权": "Waiting for USB permission",
  "模拟设备": "Simulated device",
  "操作失败": "Operation failed",
  "相机连接中断": "Camera connection lost",
  "等待相机重新连接": "Waiting for camera to reconnect",
  "等待相机重新连接…": "Waiting for camera to reconnect…",
  "正在刷新状态…": "Refreshing status…",
  "状态已更新。": "Status updated.",
  "Action 5 工作台": "Action 5 Workbench",
  "DJI Action 5 Pro · 本地工作台": "DJI Action 5 Pro · Local workbench",
  "Action 5 Pro · 本地工作台": "Action 5 Pro · Local workbench",
  "Action 5 Pro / QCS8550 / 已记录固件 profile。非官方工具，不承诺跨机型、跨固件或全部拍摄模式。": "Action 5 Pro / QCS8550 / recorded firmware profiles. Unofficial tool; no guarantee across models, firmware or all shooting modes.",
  "恢复类型": "Recovery type",
  "回滚本次准备（推荐）": "Roll back this preparation (recommended)",
  "用原始材料恢复": "Restore from original materials",
  "原始材料清单路径": "Original material manifest path",
  "恢复 userdata 备份": "Restore userdata backup",
  "再次输入本机序列号才允许恢复 userdata": "Re-enter this camera serial to allow userdata restore",
  "预览恢复内容（不会写入）": "Preview recovery contents (no write)",
  "写入并恢复这 3 个分区": "Write and restore these 3 partitions",
  "修复原厂启动": "Repair factory boot services",
  "忘记本机准备进度": "Forget local preparation progress",
  "同时写入工程 userdata（高风险，会覆盖当前": "Also write engineering userdata (high risk; overwrites current",
  "再次输入本机序列号才允许写入 userdata": "Re-enter this camera serial to allow userdata write",
  "Native 能力包（离线 SDK）": "Native capability packages (offline SDK)",
  "“回滚本次准备”只恢复本次准备前的 ABL/devinfo，不会清除相机设置或 /data；只有需要恢复原始分区时才用“原厂恢复”。如果恢复后仍看到 FactoryMode/调试菜单，需要在相机上执行恢复出厂设置。": "Roll back this preparation only restores the ABL/devinfo from before this preparation and does not clear camera settings or /data; use Restore original materials only when the original partitions are required. If FactoryMode/debug menus remain after recovery, perform a factory reset on the camera.",
  "“预览恢复内容”只读取并列出将恢复的 ABL/devinfo 和校验值，不会写入；确认预览后才执行写入。此恢复不会清理 /data 中的调试设置，也不会自动恢复出厂。": "Preview recovery contents only reads and lists the ABL/devinfo and checksums to be restored; it writes nothing. Writing starts only after the preview is confirmed. This recovery does not clear debug settings in /data or perform a factory reset.",
  "启动、依赖与安装恢复": "Startup, dependencies and install recovery",
  "命令行与双屏诊断": "CLI and dual-display diagnostics",
  "照片强化": "Photo enhancement",
  "拍照 LUT、机内预览/直出、2x、1:1/2.39:1、JPEG+RAW": "Photo LUT, in-camera preview/output, 2x, 1:1/2.39:1, JPEG+RAW",
  "工程界面能力包": "Engineering UI package",
  "与二次下拉调试页（安装包）": "and secondary-dropdown debug pages (package)",
  "工作台操作失败。": "Workbench operation failed.",
  "未自动重试写入；请刷新页面并检查当前状态。": "The write was not retried automatically; refresh the page and check the current state.",
  "响应不是有效的 JSON 回执。": "The response was not a valid JSON receipt.",
  "设备连接": "Device connection",
  "线接反？": "Cable reversed?",
  "手机在充电 = 主从反了。拔掉重插，直到相机被充电、手机弹出 USB 权限。": "Phone charging = reversed roles. Replug until the camera is charging and the phone shows the USB permission prompt.",
  "重新插拔数据线，相机 USB 菜单选“仅充电”，再点刷新。": "Replug the data cable, choose Charge only in the camera USB menu, then refresh.",
  "当前平台版本暂不提供 9008/EDL 刷机；可以继续查看设备状态。": "This platform build does not yet provide 9008/EDL flashing; you can still view device status.",
  "当前平台版本暂不提供 Root ADB；扩展包安装不可用。": "This platform build does not yet provide Root ADB; extension installation is unavailable.",
  "等待相机连接：请用数据线连接已 Root 的相机，并在系统弹窗允许 USB 访问。": "Waiting for camera: connect the Rooted camera by USB and allow USB access in the system prompt.",
  "相机连接已中断。请重新插拔 USB 线，并在相机 USB 菜单选择“仅充电”。": "Camera connection was lost. Replug the USB cable and choose Charge only in the camera USB menu.",
  "工作台会话已刷新，请重新加载页面后再试。": "The Workbench session was refreshed; reload the page and try again.",
  "操作失败，请查看诊断信息。": "Operation failed; check diagnostics.",
  "连接已 Root 的相机并在系统弹窗允许 USB 访问。": "Connect a Rooted camera and allow USB access in the system prompt.",
  "等待相机重新连接…": "Waiting for camera to reconnect…",
  "恢复已写入，等待相机重新开机": "Recovery written; waiting for camera to reboot",
  "恢复已写入，等待相机启动确认": "Recovery written; waiting for boot confirmation",
  "可以安装扩展包": "Extensions can be installed",
  "设备已 Root；切换到“扩展包”选择要安装的能力。刷机和恢复操作仍在当前页。": "Device is Rooted; switch to Extensions to install capabilities. Flashing and recovery remain on this page.",
  "相机已连接，可以开始备份并解锁": "Camera connected; ready to back up and unlock",
  "将先备份当前 ABL 与 devinfo，再写入解锁信息和工程引导。不会写 userdata。": "Will back up current ABL and devinfo, then write unlock info and the engineering bootloader (ABL). userdata is not written.",
  "已检测到 9008。现在可以松开深刷线按钮；可点“读取并备份（只读）”，不会写入相机。": "9008 detected. You can release the deep-flash button; Read and back up (read-only) is available and writes nothing.",
  "发现多台 USB 设备": "Multiple USB devices found",
  "只保留要操作的相机，断开其他 USB 设备后点“刷新”。": "Keep only the target camera connected, disconnect other USB devices, then refresh.",
  "普通 USB 已连接，等待进入 9008": "Normal USB connected; waiting for 9008",
  "相机已连接（普通 USB）": "Camera connected (normal USB)",
  "扩展包可直接使用；刷机或解锁请用深刷线进入 9008。": "Extensions are available directly; use the deep-flash cable to enter 9008 for flashing or unlocking.",
  "当前版本只读取连接状态，不会写入相机。": "This version only reads connection state and does not write to the camera.",
  "把相机用 USB 连接到这台设备。": "Connect the camera to this device by USB.",
  "设备已连接，请查看当前状态": "Device connected; check the current state",
  "已就绪": "Ready",
  "未就绪": "Not ready",
  "缺少材料": "Missing materials",
  "校验未通过": "Verification failed",
  "未选择": "Not selected",
  "未说明": "Not specified",
  "等待材料状态": "Waiting for material status",
  "正在刷新设备状态…": "Refreshing device status…",
  "正在读取扩展包状态": "Reading extension package status",
  "请在手机弹窗允许 USB 访问。": "Allow USB access in the phone prompt.",
  "已识别 Root ADB，正在读取相机上的能力包状态。请稍候，或点下方刷新。": "Root ADB detected; reading capability package state from the camera. Wait or refresh below.",
  "等待设备": "Waiting for device",
  "已安装": "Installed",
  "可安装": "Installable",
  "未导入": "Not imported",
  "已加载": "Loaded",
  "未加载": "Not loaded",
  "已熔断": "Tripped",
  "未熔断": "Not tripped",
  "已关闭": "Disabled",
  "已启用": "Enabled",
  "Android 端支持 9008 只读备份与写入解锁：会先备份、写入后回读校验，失败自动回滚，userdata 不写。进入 9008 时请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开——手机端通常比电脑慢。": "Android supports read-only 9008 backup and write/unlock: it backs up first, reads back and verifies after writing, and rolls back automatically on failure; userdata is not written. For 9008, hold the deep-flash button until this page shows 9008/EDL connected, then release. The phone side is usually slower than a computer.",
  "支持 9008 只读备份与写入解锁；扩展包安装也可用。写入会先备份并校验，失败自动回滚。": "Supports read-only 9008 backup and write/unlock; extension installation is also available. Writes back up and verify first, with automatic rollback on failure.",
  "把相机用 USB 连接到这台设备；若要进入 9008，请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开。": "Connect the camera to this device by USB; for 9008, hold the deep-flash button until this page shows 9008/EDL connected, then release.",
  "USB 状态：未发现相机 USB": "USB status: no camera USB found",
  "数据保护：当前是普通 USB，未读取扩展安装状态；默认不写 userdata。": "Data protection: normal USB; extension install state was not read; userdata is not written by default.",
  "数据保护：当前平台只读 USB 状态，不会写入相机数据。": "Data protection: this platform only reads USB state and never writes camera data.",
  "数据保护：检测到已安装扩展；默认保留当前 /data 与扩展配置。写入 userdata 必须再次输入本机序列号。": "Data protection: installed extensions detected; current /data and extension configuration are kept by default. Writing userdata requires re-entering the camera serial.",
  "数据保护：未检测到已安装扩展；默认仍不写 userdata。": "Data protection: no installed extensions detected; userdata is still not written by default.",
  "状态未知；默认不写 userdata。": "Unknown state; userdata is not written by default.",
  "诊断信息": "Diagnostics",
  "路径、版本、SHA-256 与操作回执": "Paths, versions, SHA-256 and operation receipts",
  "等待相机连接": "Waiting for camera",
  "USB 状态：": "USB status: ",
  "数据保护": "Data protection: ",
  "9008 相机已连接，可以开始备份并解锁": "9008 camera connected; ready to back up and unlock",
  "C to C 线接反？": "C-to-C cable: host/device roles reversed?",
  "ADB 已连接": "ADB connected",
  "普通 USB 已连接": "Normal USB connected",
  "9008/EDL 已连接": "9008/EDL connected",
  "900e 中间态": "900e intermediate state",
  "发现多台设备": "Multiple devices found",
  "Root ADB 已连接": "Root ADB connected",
  "9008/EDL 已连接，可备份或写入解锁": "9008/EDL connected; ready to back up or write/unlock",
  "9008/EDL 已连接（只读）": "9008/EDL connected (read-only)",
  "相机停在 900e 中间态": "Camera is in the 900e intermediate state",
  "确认安装": "Confirm install",
  "确认卸载": "Confirm uninstall",
  "确认回退": "Confirm rollback",
  "安装": "Install",
  "更新": "Update",
  "卸载": "Uninstall",
  "回退到上一版本": "Roll back to previous version",
  "回退并移除": "Roll back and remove",
  "正在读取状态…": "Reading status…",
  "正在读取安装方案…": "Reading install plan…",
  "正在读取离线运行日志…": "Reading offline runtime log…",
  "正在读取 9008 分区…": "Reading 9008 partitions…",
  "9008 写入后的操作步骤": "Steps after the 9008 write",
  "FactoryMode 与二次下拉调试页（安装包）": "FactoryMode and secondary-dropdown debug pages (install package)",
  "USB 状态：DJI 普通 USB，ADB 未就绪 · DJI 普通 USB 已枚举，但目标相机 ADB 未就绪。 · 日志显示 USB/配件授权相关记录；请查看 macOS 弹窗并点“允许”。": "USB status: DJI normal USB, ADB not ready · DJI normal USB enumerated, but the target camera ADB is not ready. · Logs show USB/accessory authorization; check the macOS prompt and click Allow.",
  "数据保护：无法读取已装扩展状态，默认保留当前 /data 与扩展配置。": "Data protection: installed-extension state is unavailable; current /data and extension configuration are kept by default.",
  "启动验证：启动验证通过 · 原厂启动已确认（普通 USB，无 ADB）": "Boot verification: passed · factory boot confirmed (normal USB, no ADB)",
  "支持 9008 只读备份与写入解锁；扩展包安装也可用。写入会先备份并校验，失败自动回滚。": "Supports read-only 9008 backup and write/unlock; extension installation is also available. Writes back up and verify first, with automatic rollback on failure.",
  "当前版本只读取这台设备的 USB 连接状态；不会写入相机。": "This version only reads this device's USB connection state; it does not write to the camera.",
  "手机在充电 = 主从反了。拔掉重插，直到相机被充电、手机弹出 USB 权限。": "Phone charging = host/device roles reversed. Replug until the camera is charging and the phone shows the USB permission prompt.",
  "重新插拔数据线，相机 USB 菜单选“仅充电”，再点刷新。": "Replug the data cable, choose Charge only in the camera USB menu, then refresh.",
  "Android 端支持 9008 只读备份（GPT/ABL/devinfo），不会写入分区；刷机与扩展包安装尚未开放。进入 9008 时请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开——手机端通常比电脑慢。": "Android supports read-only 9008 backup (GPT/ABL/devinfo) and does not write partitions; flashing and extension installation are not yet available. For 9008, hold the deep-flash button until this page shows 9008/EDL connected, then release. The phone side is usually slower than a computer.",
  "Android 端当前只提供设备连接状态；9008/EDL 刷机与扩展包安装将在后续版本开放。进入 9008 时请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开——手机端通常比电脑慢。": "The Android build currently provides only device connection state; 9008/EDL flashing and extension installation will come in a later version. For 9008, hold the deep-flash button until this page shows 9008/EDL connected, then release. The phone side is usually slower than a computer.",
  "等待相机连接：请用数据线连接已 Root 的相机，并在系统弹窗允许 USB 访问。": "Waiting for camera: connect the Rooted camera by USB and allow USB access in the system prompt.",
  "相机连接已中断。请重新插拔 USB 线，并在相机 USB 菜单选择“仅充电”。": "Camera connection was lost. Replug the USB cable and choose Charge only in the camera USB menu.",
  "相机停在 Sahara 错误状态。请拔掉电池后重新进入 9008，再试一次。": "The camera is in the Sahara error state. Remove the battery, re-enter 9008 and try again.",
  "进入 Firehose 超时，写入尚未开始。请确认 9008 连接稳定，必要时重新插拔深刷线再试。": "Firehose timed out before any write began. Confirm the 9008 connection is stable and, if needed, replug the deep-flash cable.",
  "USB 通信中断，写入尚未开始。请重新插拔深刷线或换一个直连 USB 口。": "USB communication was interrupted before any write began. Replug the deep-flash cable or use a direct USB port.",
  "工作台会话已刷新，请重新加载页面后再试。": "The Workbench session was refreshed; reload the page and try again.",
  "还没有完成设备确认。请确认 9008 相机后重试。": "Device confirmation is not complete. Confirm the 9008 camera and retry.",
  "无法确认 9008 相机的 8 位序列号，写入尚未开始。请重新插拔深刷线，等页面重新显示“9008/EDL 已连接”后再试。": "Cannot confirm the camera's 8-character serial number; the write has not started. Replug the deep-flash cable and retry after the page shows 9008/EDL connected again.",
  "安装过程中 ADB/USB 连接断开了，本次安装未确认完成。请重新插拔数据线，等页面重新显示“相机已 Root”后再刷新；若仍提示有未完成操作，先点“恢复中断操作”，不要直接重复安装。": "ADB/USB disconnected during installation, so completion was not confirmed. Replug the data cable, wait until the page shows Camera Rooted again, then refresh. If an unfinished operation is still reported, use Recover interrupted operation instead of repeating the install.",
  "所选能力包没有可回退的历史版本。回退不是撤销卸载；只有在之前有安装/卸载记录时才能恢复上一版本。": "The selected package has no rollback history. Rollback is not undo-uninstall; the previous version can be restored only when install/uninstall history exists.",
  "将生成一份本地诊断文本，仅供你自己保存/提交；不会自动上传。继续？": "Generate a local diagnostics text for you to save/submit; it is never uploaded automatically. Continue?",
  "退出工作台？相机的安装/刷机状态不会因此回滚。": "Quit Workbench? The camera's install/flash state will not be rolled back.",
  "工作台已退出，可以关闭此页面。": "Workbench stopped; you can close this page.",
  "诊断文件已生成，请先检查内容再分享。": "Diagnostics file generated; review it before sharing.",
  "诊断文件已保存。": "Diagnostics file saved.",
  "请同时选择能力包和配套签名。": "Select both the capability package and its signature.",
  "正在验证能力包…": "Verifying capability package…",
  "当前没有已安装的扩展包。": "No extension packages are currently installed.",
  "正在检查依赖…": "Checking dependencies…",
  "正在读取状态…": "Reading status…",
  "正在读取安装方案…": "Reading install plan…",
  "正在读取离线运行日志…": "Reading offline runtime log…",
  "正在读取 9008 分区…": "Reading 9008 partitions…",
  "库：": "Libraries: ",
  "写入：": "Writes: ",
  "Foundation 要求：": "Foundation requirement: ",
  "登记信任锚：": "Register trust anchors: ",
  "撤回信任锚：": "Remove trust anchors: ",
  "事务写入：": "Transactional writes: ",
  "native 安装计划为空。": "The native install plan is empty.",
  "（无离线日志）": "(no offline log)",
  "所选升级路线": "Selected route",
  "本机准备进度已归档。": "Local preparation progress archived.",
  "正在刷新设备状态…": "Refreshing device status…",
  "已核对相机身份，进入 9008 后可继续准备。": "Camera identity confirmed; continue preparation after entering 9008.",
  "恢复预览已生成；只有确认预览后才会写入。": "Recovery preview generated; writing starts only after confirmation.",
  "启动验证通过。": "Boot verification passed.",
  "原厂启动已修复并通过验证。": "Factory boot repaired and verified.",
  "启动尚未验证，请查看设备准备状态。": "Boot is not verified yet; check device preparation status.",
  "设备准备回执明确表示尚未写入；请检查当前状态，切勿重复写入。": "The preparation receipt explicitly says no write occurred; check the current state and do not repeat the write.",
  "写入已校验；请按页面步骤换普通数据线、唤醒相机，再验证启动。": "Write verified; follow the page steps to switch to a normal cable, wake the camera and verify boot.",
  "恢复已校验，正在继续确认启动状态。": "Recovery verified; continuing to confirm boot status.",
};

const REVERSE = Object.fromEntries(Object.entries(EN).map(([zh, en]) => [en, zh]));

function preserveSpace(original, replacement) {
  const start = original.match(/^\s*/)?.[0] || "";
  const end = original.match(/\s*$/)?.[0] || "";
  return start + replacement + end;
}

function translateDynamic(value) {
  let match;
  if ((match = value.match(/^已安装 (.+)$/))) return "Installed " + match[1];
  if ((match = value.match(/^可安装 (.+)$/))) return "Installable " + match[1];
  if ((match = value.match(/^来源 (.+)$/))) return "Source " + match[1];
  if ((match = value.match(/^发现 (\d+) 个更新$/))) return "Found " + match[1] + " update(s)";
  if ((match = value.match(/^在线版本（本机 (.+?)）(.*)$/))) return "Online version (local " + match[1] + ")" + match[2];
  if ((match = value.match(/^已下载并导入 (.+?)；请在列表中勾选后安装。$/))) return "Downloaded and imported " + match[1] + "; tick it in the list, then install.";
  if ((match = value.match(/^正在读取(状态|安装方案|离线运行日志|9008 分区)…$/))) return {"状态":"Reading status…","安装方案":"Reading install plan…","离线运行日志":"Reading offline runtime log…","9008 分区":"Reading 9008 partitions…"}[match[1]];
  if ((match = value.match(/^在线目录不可用：(.+)。本地包仍可使用。$/))) return "Online catalog unavailable: " + match[1] + ". Local packages remain available.";
  if ((match = value.match(/^(.+) 的目录已过期；本地包仍可使用。请检查更新。$/))) return match[1] + " catalog has expired; local packages remain available. Check for updates.";
  if ((match = value.match(/^(.+) 暂不可达，正在使用上次缓存（(.+)）。$/))) return match[1] + " is unreachable; using the last cached catalog (" + match[2] + ").";
  if ((match = value.match(/^(.+) 暂不可达，正在使用上次缓存。$/))) return match[1] + " is unreachable; using the last cached catalog.";
  if ((match = value.match(/^正在读取(.+)…$/))) return "Reading " + match[1] + "…";
  return null;
}

function translateText(value, language) {
  if (typeof value !== "string" || !value || /^\s*$/.test(value)) return value;
  const trimmed = value.trim();
  if (language === "zh") {
    const zh = REVERSE[trimmed];
    return zh ? preserveSpace(value, zh) : value;
  }
  const exact = EN[trimmed];
  if (exact) return preserveSpace(value, exact);
  const dynamic = translateDynamic(trimmed);
  return dynamic ? preserveSpace(value, dynamic) : value;
}

const ATTRS = ["title", "aria-label", "placeholder", "alt"];

function translateElement(root, language) {
  if (!root) return;
  if (root.nodeType === Node.TEXT_NODE) {
    const next = translateText(root.nodeValue, language);
    if (next !== root.nodeValue) root.nodeValue = next;
    return;
  }
  if (root.nodeType !== Node.ELEMENT_NODE) return;
  if (root.matches("script,style,pre,code")) return;
  for (const attr of ATTRS) {
    if (!root.hasAttribute(attr)) continue;
    const current = root.getAttribute(attr);
    const next = translateText(current, language);
    if (next !== current) root.setAttribute(attr, next);
  }
  for (const child of root.childNodes) translateElement(child, language);
}

let language = "zh";
let observer;
let applying = false;

function applyLanguage(next, persist = true) {
  language = next === "en" ? "en" : "zh";
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  document.documentElement.setAttribute("data-a5-lang", language);
  document.title = language === "zh" ? "Action 5 工作台" : "Action 5 Workbench";
  if (persist) localStorage.setItem(STORAGE_KEY, language);
  applying = true;
  translateElement(document.body, language);
  applying = false;
  const toggle = document.getElementById("lang-toggle");
  if (toggle) {
    toggle.textContent = language === "zh" ? "EN" : "ZH";
    toggle.setAttribute("aria-label", language === "zh" ? "Switch to English" : "切换到中文");
    toggle.title = language === "zh" ? "Switch to English" : "切换到中文";
  }
}

export function getLanguage() { return language; }
export function setLanguage(next) { applyLanguage(next, true); }

export function initI18n() {
  if (observer) return language;
  let saved = null;
  try { saved = localStorage.getItem(STORAGE_KEY); } catch { /* storage may be disabled */ }
  const query = new URLSearchParams(location.search).get("lang");
  const system = String(navigator.language || navigator.languages?.[0] || "").toLowerCase();
  applyLanguage(saved || query || (system.startsWith("zh") ? "zh" : "en"), false);
  document.documentElement.setAttribute("data-a5-lang", language);
  observer = new MutationObserver((records) => {
    if (applying || language === "zh") return;
    for (const record of records) {
      if (record.type === "characterData") translateElement(record.target, language);
      for (const node of record.addedNodes) translateElement(node, language);
    }
  });
  observer.observe(document.body, { subtree: true, childList: true, characterData: true });
  const nativeConfirm = window.confirm.bind(window);
  window.confirm = (message) => nativeConfirm(translateText(String(message), language));
  document.getElementById("lang-toggle")?.addEventListener("click", () => {
    applyLanguage(language === "zh" ? "en" : "zh", true);
  });
  return language;
}

export function t(chinese) { return language === "en" ? translateText(chinese, "en") : chinese; }
