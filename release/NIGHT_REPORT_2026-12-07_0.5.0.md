# 2026-12-07 夜间工作交接：0.5.0

## 0. 概览

- 开始：2026-12-07 01:46 左右
- 停止：2026-12-07 02:05 左右（提前完成软件/发布范围）
- 用户状态：已去睡觉，授权自主决策
- 未做：真实相机包安装/卸载/回退、EDL 只读/写入、相机侧真机验收（按用户要求留到之后）
- 结论：**0.5.0 的在线能力包目录、Android/macOS 接入、构建、单元测试、macOS smoke、GitHub Release 已完成；相机真机验收待用户。**

## 1. 版本与发布

- 版本：**0.5.0**
- main：`5bb6fb3`
- tag：`v0.5.0`
- GitHub Release：https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.0

### 最终产物

```text
APK  cf4e47fa7adbe6460ec59fd8be184db076ced34609d57337a70e819ea0a41767
DMG  2b41d78c09a040f25300ae78326474a7c3628bebef76adf6003e47360d8a195f
```

Release 内另有：

```text
catalog.json
catalog.json.sig
a5-devtools-ui-0.4.0-...tar.gz (+ .sig)
a5-photo-enhance-0.4.4-...tar.gz (+ .sig)
SHA256SUMS-0.5.0.txt
```

catalog：

```text
sha256 594fcd3730169ce35da266e32a62418c23d1155cdb3a1f6626e04b0ee2f35f11
```

## 2. 这一轮做了什么

### 2.1 Node / macOS 在线目录

新增/修改：

- `workbench/cloud-catalog.mjs`：GitHub 默认源、raw fallback、`urls[]`、host allowlist、mixed-case ID、`expires_at`；
- `workbench/cloud-source.mjs`：成对拉取 catalog+sig、验签先于解析、手动重定向、缓存、过期、多镜像、下载/SHA/导入；
- `workbench/local-server.mjs`：
  - `GET /api/cloud/status`
  - `POST /api/cloud/check`
  - `POST /api/cloud/import`
  - `POST /api/cloud/clear-cache`
- `workbench/web`：最小在线能力包面板（检查/有更新/下载导入/错误提示）；
- `workbench/contract.json`：新增 `cloud` 能力与 4 条 route；
- macOS shell 已把 `capability-release-public.pem` 作为 trust key 传入（原有）。

### 2.2 Android 在线目录

新增/修改：

- `CloudSource.kt`：Android 原生 catalog/签名/缓存/手动重定向/多镜像/SHA/导入；
- `CloudSourceTest.kt`；
- `WorkbenchServer` 四条 cloud 路由；
- `MainActivity` 初始化 CloudSource；
- `WorkbenchContract`：`cloud:true`，四条路由；
- `network_security_config.xml`：默认禁明文，仅 `127.0.0.1`/`localhost` 允许；
- `build.sh` 打包 `capability-release-public.pem`。

### 2.3 包信任修复

发现一个关键事实：

- `devtools-ui` 0.4.0 用旧 `release-public.pem`（a2c9…）签名；
- `photo-enhance` 0.4.4 用 `capability-release-public.pem`（a3c6…）签名；
- Android 原 `ArchiveImporter` 只信任旧 key，在线导入 photo 会验签失败。

已修：

- Android `ArchiveImporter` 同时接受两把公钥；
- 新增真实 photo package 的 JVM 验签测试；
- macOS 原本就通过 `--trust-key` 同时接受两把 key。

### 2.4 a5CLI / 包布局

- 预置 `CLI_LEGACY`（0.4.0，11 项）和 `CLI_041`（12 项）；
- 真实 0.4.0 包 `load_archive` 通过；
- **0.5.0 继续发布 a5CLI 0.4.0**：旧 `release-public.pem` 对应的私钥不在本机，无法重签 `build.json`/默认包；0.5.0 没有冒险做信任轮换。

### 2.5 发布与验证

已完成：

- APK 0.5.0 构建、安装 Xiaomi 14；
- Android 实机确认 `cloud:true`，`/api/cloud/check` 从公网 catalog 返回两个 optional 包；
- Android 实机 `cloud/import` 下载并导入 `photo-enhance 0.4.4` **成功**（未连接相机、未安装到相机）；
- macOS 0.5.0 DMG 构建，smoke PASS；
- 公网下载 catalog、验签、两个 optional 包 SHA 校验通过；
- Release 上传/发布完成；
- APK 在修复后重新构建并替换了 Release 资产（最终 cf4e…）。

## 3. 测试结果

```text
Node catalog + cloud-source tests : 17/17
Contract                          : 28 routes / 16 capabilities
Android JVM                       : 239 tests, 0 failures/errors
Android CloudSourceTest           : 4/4
Android PackageImportTest         : 真实 photo/devtools 验签通过
macOS smoke                       : PASS
公网 catalog 验签                  : PASS
公网 optional 包 SHA               : PASS
```

## 4. 需要用户支持/后续

1. **相机真机验收**
   - Workbench 0.5.0 对相机的安装/卸载/回退；
   - EDL 只读/9008 验收；
   - 未执行任何相机写入。
2. **a5CLI 0.4.1**
   - 旧 `workbench/release-public.pem` 的私钥不在本机；
   - 如要发布 a5CLI 0.4.1，需要找回旧私钥，或批准一次默认包信任轮换（0.5.0 未做）。
3. **macOS 公证**
   - 当前无 Developer ID，0.5.0 DMG 仍 ad-hoc 签名；
   - release notes 已明确 `notarization=not-performed`。
4. **UI 真机观感**
   - Android cloud API 已实机验证，但云端面板在无相机/无 Root 时被 gate 隐藏，未看到有相机时的完整在线面板。
5. **可选**
   - R2 镜像没有同步 0.5.0；当前默认 GitHub Release + raw fallback 已工作。
   - Windows 版没有开始（另立分支）。

## 5. 关键决策/调整

- 默认 catalog 使用 **GitHub Release 资产**，不用 GitHub Pages（未启用），raw 为备用；
- 在线 catalog **只含 optional 包**：photo-enhance、devtools-ui；Foundation/a5CLI 是随包默认包，不走在线导入；
- catalog 30 天有效；缓存 24h；
- 图省事不把 a5CLI 0.4.1 硬塞进 0.5.0；旧私钥缺失是真实 blocker；
- Android 双 key 信任是这轮发现的必要修复，已纳入 0.5.0；
- 没有自动安装：在线下载只导入本地，用户仍需走现有安装确认；
- 没有修改相机分区/EDL/包状态。

## 6. 产物/文档

- `release/RELEASE_NOTES_0.5.0_2026-12-07.md`
- `CHANGELOG.md`
- `CURRENT_STATE.md`
- `capability-catalog/v1/catalog.json(.sig)`
- `dist/cloud-0.5.0/`
- `release/PLAN_0.5.0_FULL_20261205.md`（执行记录）
