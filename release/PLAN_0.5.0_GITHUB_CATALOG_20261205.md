# 0.5.0：GitHub 能力包目录与在线安装

日期：2026-12-05  
分支：`feat/cloud-catalog-github-20261205`  
基线：main / 0.4.1

## 目标

0.5.x 的在线能力包检查和安装不再依赖个人站：

- 版本清单：GitHub Pages / 仓库 raw / Release 附件；
- 安装包：GitHub Release Assets；
- 可选镜像：Cloudflare R2；
- 客户端只拉静态签名 catalog，不轮询 GitHub API；
- 离线、限流、GitHub 不可达时仍可用本地包。

## 版本策略

- 当前开发版本：**0.5.0**
- 0.5.1 只用于 0.5.0 发布后的修复，不作为首个 0.5 版本。

## 已导入基础

- `workbench/cloud-catalog.mjs`
- `workbench/cloud-catalog.test.mjs`
- `workbench/android/.../CloudCatalog.kt`
- `workbench/android/.../CloudCatalogTest.kt`
- `tools/build-cloud-catalog.py`

这是纯解析/版本策略层，不做网络 I/O、不安装。

## 需要在 0.5.0 完成

### 1. 源与协议

- [ ] 默认 catalog URL 从 `packages.morningcraft.cc` 改为 GitHub Pages/raw；
- [ ] catalog 允许绝对 HTTPS URL，并限制允许的 host；
- [ ] 每个包支持 `urls[]`（GitHub 主源 + R2 镜像 + 将来其他镜像）；
- [ ] 保留相对 URL 以兼容 GitHub Pages 自托管；
- [ ] catalog 加 `expires_at` / `generated_at`，客户端拒绝过期或过于陈旧；
- [ ] 不调用 `api.github.com` 做每次检查；静态 catalog + 缓存。

### 2. 信任

- [ ] catalog 由项目 Ed25519 私钥签名，客户端内置公钥；
- [ ] 下载包继续验证现有包签名 + SHA-256；
- [ ] 拒绝降级/回滚式在线版本；
- [ ] URL 仅 HTTPS，拒绝 `http://`、`..`、非允许 host；
- [ ] 不自动安装；必须用户确认；
- [ ] 签名私钥不进入 GitHub Actions。

### 3. 发布流水线

- [ ] 生成 catalog（版本、profile、requires、sha256、size、urls）；
- [ ] 本地签名 `catalog.json.sig`；
- [ ] 上传包 + catalog + sig 到 GitHub Release；
- [ ] 可选同步 R2；
- [ ] 发布后校验公网 SHA-256 和签名；
- [ ] 版本 tag 使用不可变 release URL，不用 `latest` 作为唯一地址。

### 4. 客户端

- [ ] Android：INTERNET 权限、HTTPS 网络配置、超时、ETag/缓存；
- [ ] macOS：Node fetch 超时、缓存、代理/离线回退；
- [ ] 检查更新 UI：可更新/已最新/检查失败/无网络；
- [ ] 显示来源（GitHub/R2/本地）与版本；
- [ ] 下载失败自动切换下一个 URL；
- [ ] 安装前校验 profile、requires、SHA、签名；
- [ ] 离线时回退本地随包能力，不阻塞启动。

### 5. 验收

- [ ] Android + macOS 各跑一次：
  - 在线较新 -> 在线；
  - 在线同版本 -> 本地；
  - 在线缺失/无效/更旧 -> 本地；
  - 断网 -> 本地；
  - GitHub 不可达 -> R2 或本地；
  - 篡改 catalog/包 -> 拒绝；
- [ ] 本地包生命周期回归（安装/卸载/回退）；
- [ ] 不触发 snapshot / 不改 userdata；
- [ ] GitHub Release + R2 双源下载 SHA 一致。

## 0.4.x 遗留，不阻塞 0.5.0 但需记录

- 口袋内 snapshot：已确认由快门键 GPIO/IRQ 230 触发，倾向硬件/机械间歇，非扩展；继续物理排查/售后。
- `ui-render` 离屏 GUI 捕获默认禁用，屏幕冻结风险未闭环；不进入 0.5.0 稳定功能。
- a5CLI 0.4.1 诊断源码未打包；0.5.0 是否随包升级需单独决定。
- macOS Developer ID/公证未做。
- Android 安装/卸载/回退在 0.4.1 修复后已完成安装/卸载回归；回退算法未改，但 0.5.0 前建议再跑一次全链路。
- EDL 写入/9008 真机验收与在线目录无直接关系，按原安全流程单独做。

## 分支阶段

1. 本文件 + 导入 catalog 解析代码（已完成）；
2. 源 URL / URL 校验 / 多镜像 + 测试；
3. 生成/签名/发布脚本；
4. Android/macOS 客户端接入；
5. 验收与 0.5.0 打包。
