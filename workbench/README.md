# Action 5 工作台 · 0.5.2.1 技术预览

## 多语言与在线目录兜底（2026-12-09）

- 前端默认按系统语言选择中文或英文；顶栏 EN/ZH 按钮可手动切换并持久化到 localStorage。词典在 workbench/web/i18n.js；静态文案已全覆盖，动态诊断文案持续补。
- 扩展在线目录顺序：GitHub Release → Cloudflare catalog → GitHub raw；三者都要求 catalog 与 .sig 同源且验签通过，全部失败才退回本地缓存并标记 stale。
- 发布路径与双发准则见 [RELEASE_ARTIFACT_PATHS_AND_FALLBACK_2026-12-09.md](../release/RELEASE_ARTIFACT_PATHS_AND_FALLBACK_2026-12-09.md)。本轮不发布。

## 双平台发布与校验（CP6，2026-12-02；未公开发布）

同一份 `dist/web-dist`（`contract_version=1`，当前 `web_dist_sha256=8f629c78…`）同时打进：

- macOS：`dist/macos/Action5-Workbench-2026-12-01-macOS.dmg`（ad-hoc 签名、未公证）
- Android：`dist/android/Action5Workbench-2026-12-01-cp5.apk`（debug 签名，CP5A；CP5B 进行中）

公开前必须通过：

```sh
node workbench/verify-release.mjs --report dist/release-notes/2026-12-02/verify-report.json
```

该脚本核对双平台产物 SHA-256/大小、内置 web-dist 逐文件与聚合 hash、同
`web_dist_sha256`/`contract_version`/版本号、DMG 内置 `contract.json` 与仓库一致性、APK dex
路由覆盖、APK/DMG 签名状态，以及是否夹带 loader/ABL/厂商镜像等不可分发材料；
APK 重建后用 `--emit-manifest` / `--check-manifest` 更新并复核清单。

当前仍有限制：DMG 内置前端 hash 落后于当前 `dist/web-dist`（需重建）；当前 APK 内嵌
Qualcomm loader（用户同意本地打包，再分发许可风险由发布方承担；APK 内置）与本地候选 ABL（已改为机内派生，不再打包）；Android
端包生命周期（CP5B）未接。详见 [发布说明](../release/RELEASE_NOTES_2026-12-02.md) 与
[开源许可清单](../release/OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md)。

工作台管理兼容 Action 5 Pro 的 0.4 能力包。普通 USB 和 9008 设备准备、已有 Root ADB 的安装和回退分别展示进度，设备准备默认保留 `/data` 与扩展配置。

- 从 `Start-Menu.command` 选择离线或相机，另有 `Start-Camera.command`、`Start-Offline.command`。默认能力包来自 `dist/workbench-acceptance`。
- 设备准备默认跳过 userdata。材料状态分别显示默认路径与含 userdata 路径的就绪情况。替换 userdata 需显式勾选并再次输入相机序列号，已有扩展和未知状态都显示数据保护提示。
- EDL 写入后进入最长 120 秒启动检查，核对同机 Root ADB、四个原厂服务和扩展启动文件。失联时保留会话回执，提示重插和唤醒，重新检测只读取启动状态。
- 旧 Foundation 服务配置仍在、扩展启动文件已丢失时，可以单独确认「修复原厂启动」。仅备份并停用固定的扩展服务配置，再检查原厂服务和根分区只读状态。
- 恢复先展示会话、来源、分区和哈希，再确认写入。「会话回滚」使用该次备份，可能包含工程引导；「原厂恢复」要求本机原始备份清单。默认两者均保留 userdata。
- 默认旧工程路线保留。在设备准备页显式选择「自研工程路线」后，只需 loader 一个本地材料；候选 ABL 在 EDL 备份后从本机 stock `abl_a`/`abl_b` 现场派生；D1 从本机会话备份生成，userdata 固定保留。启动检查同时核对 Root、原厂服务和 engineering／secure_debug 参数。 [自研路线实施说明](../release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)
- 0.4 四包安装、照片包卸载、重装和回退已有真机回执。11 月 29 日的旧 EDL 流程写 userdata 后曾丢失扩展载荷并卡 logo，经 DSH 修复。此分支的新流程仅做离线和浏览器模拟，真机验收由 DSH 接续。

源码模式使用 Node.js 22、Python 3.10+、adb。浏览器、CLI 和模拟验收方法见 [安全流程实施说明](../release/WORKBENCH_EDL_SAFE_FLOW_IMPLEMENTATION.md)，支持边界见 [支持范围](SUPPORT_MATRIX.md)。诊断导出保存在本机。

设备准备错误现在显示 API 状态和可读原因，进程诊断日志保存在本机 Prep/logs。过期会话的只读请求可刷新后恢复，写入错误后先核对会话和启动状态。 [最新验收修复](../release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)


## 跨平台计划

当前工作台是 Mac 源版。后续目标是同一套响应式前端同时发布 macOS DMG 和 Android APK，macOS/Android 各自实现完整后端适配。顺序与 API 合约见：

- [跨平台架构](../release/WORKBENCH_CROSS_PLATFORM_ARCHITECTURE_2026-12-01.md)
- [实施计划](../release/WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md)
- [实验机验收计划](../release/WORKBENCH_EXPERIMENT_ACCEPTANCE_PLAN_2026-12-01.md)
