# 支持记录：Root 后首次安装扩展失败（粉丝诊断包，0.4.1）

- **日期**：2026-12-07
- **来源**：测试群粉丝，三份诊断导出（action5-workbench-diagnostics-2026-12-07T13-28/13-31*.json）
- **结论**：**Root/解锁已经完成**；失败由 **0.4.1 Android 的两个独立 bug** 造成，与粉丝的设备、固件、操作无关。已修复并产出 0.5.0 热修测试包。

## 1. 诊断包里的确定事实

| 项 | 值 | 含义 |
|---|---|---|
| app_version | **0.4.1**（web_dist_sha256 `c1a45c3f…`，对应 2026-12-03 public APK） | 粉丝不是 0.5.0 |
| state.root_adb | **true** | Root ADB 已建立 |
| preparation.state | `phase=root_adb, serial=906CADB5` | 已进入 Root 准备阶段 |
| adb | `ready=true, state=adb-ready, serial=906CADB5` | ADB 连接正常 |
| kernel / architecture | `5.15.123-ab602 / aarch64` | 与当前 profile 一致 |
| state.installed | `{}` | **相机上一个扩展包都还没装**（所以首次安装必须从 foundation 开始） |
| 最近错误 | `API 400: {"error":"随包能力包验签失败。","code":"import_invalid"}` | 见 §2 bug B |

## 2. 两个独立 bug（都是我们的）

### Bug A：默认包 foundation 无签名被强制验签

- 引入：`2e87cfd`（2026-12-02），`PackageService.apply()` 改成所有包都必须有签名。
- 冲突：APK 内默认包 `foundation`/`a5CLI` 按设计没有单独 Ed25519 签名（完整性由 `assets/a5-packages/build.json` 的 SHA-256 固定）。
- 表现：`能力包缺少签名：foundation`（`import_invalid`）。
- 修复：`installSignature()` 仅放行“随包默认包 + 无导入记录 + 无签名”，其余仍强校验；回归测试 `PackageDefaultsInstallTest`。

### Bug B：0.4.1 APK 缺 capability 公钥，photo-enhance 随包签名验不过

- 事实（离线验证，0.4.1 public APK 资产）：

| 包 | 签名私钥 | 0.4.1 APK 内置公钥 | 结果 |
|---|---|---|---|
| photo-enhance 0.4.4 | **capability** | 只有 release | ❌ `Signature Verification Failure` |
| devtools-ui 0.4.0 | release | 有 release | ✅ `Signature Verified Successfully` |

- 0.4.1 APK 的 `assets/a5-host/` **只有 `release-public.pem`，没有 `capability-release-public.pem`**；双公钥支持是 `9f3319a`（2026-12-07 02:03，晚于 0.4.1）。
- 表现：`随包能力包验签失败。`（`import_invalid`）。粉丝先点“安装”（撞 Bug A），再点随包可选包导入/安装（撞 Bug B），所以两次报错不同。
- 0.5.0 已包含两把公钥，所以 Bug B 在 0.5.0 不存在。

## 3. 0.5.1 候选包（两个 bug 都已修）

| 项 | 值 |
|---|---|
| 文件 | `dist/android/Action5Workbench-0.5.1-2026-12-07-public.apk` |
| SHA-256 | `90297a8fcb571223080cd73e3e2c3fd6625191b2754d0c489a0795676ee33344` |
| 大小 / 版本 | 2,113,520 bytes；versionName 0.5.1 / versionCode 202612071；v3.2 hybrid 签名（EC P-384 + ML-DSA-65） |
| 签名 | 与 0.4.1/0.5.0 public APK 相同（Android Debug，SHA-256 `c6136fea…`）→ 可直接覆盖安装 |
| 离线验证 | foundation/a5CLI 与 build.json SHA 一致；photo-enhance 用 **capability** 公钥验签通过；devtools-ui 用 **release** 公钥验签通过；全量 JVM **245 tests，0 failures/errors**（含新增 6 项回归）；构建脚本已加双公钥+随包签名检查 |

## 4. 粉丝操作

1. 覆盖安装热修 APK（不用卸载；包名/签名/版本号兼容）。
2. 打开 Workbench → 确认“相机已 Root” → 安装扩展（foundation + 可选包一次勾选即可）。
3. 若仍失败：把新错误 JSON 和 `Download/Action5Workbench/` 诊断导出发回。
4. 不要手动改相机包目录、不要反复重启服务。

## 5. 给粉丝的回复模板

> 看你的诊断包了：**Root 已经成功了**（root_adb=true、ADB 正常、机型/内核都对），相机上一个扩展包还没装，所以第一次装会从基础包开始。你看到的两个报错其实是我们 0.4.1 的两个 bug：
> ① 基础包 foundation 按设计不带单独签名，却被旧版强制验签；
> ② 0.4.1 的安装包里漏了 photo-enhance 用的那把公钥，所以随包 photo-enhance 验签必失败。
> 两个都修好了，已发 **0.5.1**：`Action5Workbench-0.5.1-2026-12-07-public.apk`（SHA-256 `90297a8f…`，正式 v3.2 hybrid 签名）。**注意：该版签名证书与旧 debug 版不同，首次安装需先卸载旧版**，再安装 0.5.1 并重试安装扩展。

## 6. 后续

- 发布侧：把该热修并入下一个版本（0.5.1 或 0.4.x 热修），顺带核对 0.4.1 线上包是否要下架/标注“仅旧扩展用户”。
- 发布检查清单新增两项：
  1. APK 必须同时包含 `a5-host/release-public.pem` 与 `a5-host/capability-release-public.pem`；
  2. 每个随包 optional `.sig` 必须能用其中一把公钥验证通过（photo-enhance 用 capability，devtools-ui 用 release）。
- 回归清单新增：“全新 Root 首装”（installed 为空）必须能一次装完 foundation + a5CLI + optional。
