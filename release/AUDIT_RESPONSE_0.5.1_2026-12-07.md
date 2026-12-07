# 0.5.1 审计回应（对 AUDIT_0.5.1_2026-12-07 的处理结果）

日期：2026-12-07  
审计报告：[AUDIT_0.5.1_2026-12-07.md](AUDIT_0.5.1_2026-12-07.md)

## 结论

- 审计发现的 **M1/M2/M3/M5/m1/m2/m6 与可立即处理的 nit 已在 0.5.1 修复并重建产物**；
- **M4 部分处理**：`apply()` 端到端测试仍缺（新增测试仍是 helper 级），类注释已改正；
- **B1 待用户决策**（APK 签名身份），未擅自更换签名/信任根；
- 0.5.1 产物已更新：APK `a129a6e0…`、JVM **245 tests 0F/0E**、cloud 目录重生成 `8df85578…`、macOS DMG 未变（`680c8edf…`）；verify-release 仍 20 pass/4 warn/0 fail。

## 逐项处理

| 编号 | 处理 | 证据 |
|---|---|---|
| B1 | **未改，待决策**：公开 APK 仍是 debug keystore；默认包仍免 Ed25519（仅构建期验签）。两个选项见下节 | `apksigner --print-certs`；`PackageService.installSignature()` |
| M1 | **已修**：`build.sh` 1g 改为 Node Ed25519 校验脚本，不再依赖 OpenSSL 3；缺 node/无可选包/签名不符均 fail，不再静默跳过 | `tools/verify-bundled-packages.mjs`、`build.sh` 1g |
| M2 | **部分修复**：构建期校验 `dist/build.json.sig` + foundation/a5CLI 的 `.sig`（release key），并校验生成素材 protocol/SHA-256/optional 签名；运行时仍不验默认包签名（等 B1 方案定） | 同上；`PackageCatalog` 增加 protocol=2 与默认包齐全校验 |
| M3 | **已修**：Android 构建每次强制重建 `dist/web-dist`；构建后断言 versionName/versionCode；同名产物默认拒绝覆盖；0.5.0“APK 实际带 0.4.1 前端”已在 release notes 说明 | `build.sh` 步骤 1/1g/aapt；`verify-release` 双平台一致 |
| M4 | **部分**：新增第 6 项 helper 测试（旧导入记录不阻断默认包）；`PackageService` 类注释改为“apply/engineering/recover 仍需 scripted transport，不在 JVM 套件内”；**apply() 端到端测试仍缺** | `PackageDefaultsInstallTest.kt`；`PackageService.kt` 注释 |
| M5 | **已修**：`A5_VERSION`/`A5_RELEASE_DATE` 必填；aapt 断言与 gradle 一致；覆盖需 `A5_OVERWRITE=1`；`BUILDING.md` 修正 Android/macOS 示例 | `build.sh` 26-40/5 段；`BUILDING.md` |
| m1 | **已修**：签名选择改为包自带 `entry.signature` 优先；随包默认包忽略陈旧 stored 记录；新增对应测试 | `installSignature()`、测试 6 项 |
| m2 | **已修**：`PackageCatalog` 校验 `protocol==2` 且 foundation/a5CLI 必须齐全，否则 `asset_invalid` | `PackageArchives.kt` |
| m3 | **部分**：release notes 增加“升级/回滚”；release/README、CURRENT_STATE 更新为 0.5.1 候选；`ROLLBACK_PLAN.md` 命名冲突未改（历史 SDK 线），已在报告标注 | 文档 diff |
| m4 | **已修**：release notes/support 记录补充“0.5.0 Android 实际打包 0.4.1 前端、0.5.1 修正” | `RELEASE_NOTES_0.5.1` |
| m5 | **未修**：versionCode 单调断言（对比历史发布）未做，仅断言 APK 与 gradle 一致 | 待后续发布脚本 |
| m6 | **已修**：门禁逐文件输出命中 release/capability key，不再笼统写“双公钥” | `verify-bundled-packages.mjs` 输出 |
| Nit 1 | 死 PEM 检查删除（1g 重写） | `build.sh` |
| Nit 2 | 测试名改为“bundled entry signature wins over a stale stored import” | 测试 |
| Nit 4 | `Start-Camera/Menu/Offline.command`、`local-server.mjs` 标签改为 0.5.1 | grep |
| Nit 3/5 | 未改：安全常量仍分散（planner/catalog/build.sh 三处）；错误文案已按 `entry.bundled` 区分 | — |

## B1 待决策（公开分发前必须定）

选项 A：换受控 release keystore 重签 APK。最彻底；代价是已装 0.4.x/0.5.x 用户必须卸载重装（app 私有 imports 丢失，相机侧包不受影响）。

选项 B：保留 debug 签名，但给 foundation/a5CLI 补 capability 签名 + APK 内 `build.json.sig`，`PackageCatalog` 加载时验签（与 macOS `verifyDefaults` 对齐）。改动更小、本机 capability 私钥可用；但 APK 外层仍是 debug 证书，更新链冒充风险仍在（只是相机载荷多一层签名闸）。

推荐：**公开发布走 A**；若本轮只是测试群灰度，选 B + release notes 明示“debug 签名”风险。需要用户确认后实施。

## 本轮产物与验证

- APK：`dist/android/Action5Workbench-0.5.1-2026-12-07-public.apk`，SHA-256 `a129a6e0a26847392c3825442025c9b020c9f508d9edf9ef8c34c397c2255572`（2,770,861 B）
- JVM：**245 tests / 0 failures / 0 errors**（21:49 之后两次构建均通过）
- 随包门禁：`node tools/verify-bundled-packages.mjs …` PASS（build.json.sig、默认包 release 签名、可选包 release/capability、素材 SHA/protocol）
- 云资产（重生成）：catalog `8df85578…`、sig `4733ac8a…`、SHA256SUMS `5e46e7a3…`；catalog capability 验签 PASS
- macOS DMG：`680c8edf…` 未变；verify-release pass=20 warn=4 fail=0

## 仍未覆盖

- `PackageService.apply()` 端到端（scripted transport）测试；
- versionCode 单调性断言；
- 真机 0.5.1 安装/卸载/回退（等实验机接入；当前 macOS 未枚举到任何 DJI 设备）。
