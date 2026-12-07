# 0.5.1 在线能力包发布清单（GitHub）

日期：2026-12-07  
状态：**资产已生成并验证，尚未上传 GitHub / 尚未更新 raw fallback**

## 0. 现状结论

- 在线目录机制在 **0.5.0 已实现并真机验证**（Android `/api/cloud/check`、`cloud/import photo-enhance 0.4.4` 成功；公网 catalog 验签、包 SHA 通过）。
- **0.5.1 APK 已继承该机制**（dex 含 `/api/cloud/check|import|status`，共享前端含在线面板），但 **0.5.1 的 GitHub Release 还没发**，线上仍是 v0.5.0 catalog。
- 0.5.1 发布 = 代码已就绪 + 发布动作未做。

## 1. 已生成的发布资产（预览，`dist/cloud-0.5.1/`）

| 文件 | SHA-256 |
|---|---|
| `Action5Workbench-0.5.1-2026-12-07-public.apk` | `90297a8fcb571223080cd73e3e2c3fd6625191b2754d0c489a0795676ee33344` |
| `catalog.json` | `386b38b384cf311a45e53fcec594ca4428fb77da743a5258a5027555067926a0` |
| `catalog.json.sig` | `0ee4edea92a1633cca8c65e4ebe6c12cfe2a4993a4278c35757ed8685e6dc59d` |
| `packages/a5-photo-enhance-0.4.4-…tar.gz` | `94de01138c89b5709e925547d1d427cc2f900fc99ae0cdd61f659cf4bb8b9bdb` |
| `packages/a5-devtools-ui-0.4.0-…tar.gz` | `b39686702a1ad0048822814428fb22a220712ebd8b1833a71f62835084d439f0` |
| `SHA256SUMS-0.5.1.txt` | `07365935f7d39040019a1aa2b9b8e82fe08ca6e4fe3b5669b39e61c08a83a1f0` |

- catalog 重新生成：`generated_at 2026-12-07T13:58:50Z`、`expires_at 2027-01-06`（30 天），包 URL 指向 `releases/download/v0.5.1/…`。
- 验签：catalog → capability 公钥 ✅（release 旧公钥 ❌，符合设计）；photo-enhance → capability ✅；devtools-ui → release ✅。

## 2. 发布步骤（建议顺序）

1. **创建 draft release v0.5.1**（不要勾 prerelease；draft 不影响 latest）。
2. 上传：APK + catalog.json + catalog.json.sig + 两个包 + 两个 .sig + SHA256SUMS-0.5.1.txt。
3. 更新 `capability-catalog/v1/catalog.json` 与 `.sig` 为与 release **字节一致**的新 catalog（raw fallback），提交并推送 main。
4. **publish release**（非 prerelease）→ GitHub latest 切换到 v0.5.1。
5. 公网验证：
   - `releases/latest/download/catalog.json` → 200 且 SHA 等于 `386b38b3…`；
   - `…/catalog.json.sig` → 200、64B；
   - 两个包 URL → 200、SHA 与 catalog 一致；
   - raw fallback 与 release catalog 字节一致。
6. 保留 **v0.5.0 release 资产不要删**：v0.5.0 catalog 的包 URL 指向它。

## 3. GitHub 网页端/仓库同步

- [ ] Release 标题/正文：写明 0.5.1 修复内容 + 在线目录资产 + 验证命令；不要标 prerelease。
- [ ] README / `workbench/QUICKSTART.md` / 下载页链接更新到 0.5.1（保留 0.5.0 归档说明）。
- [ ] `capability-catalog/README.md` 的示例 SHA/版本更新（若人工引用）。
- [ ] 可选 R2 镜像：同步包与 catalog 到 `download.morningcraft.cc`，并用 `--mirror-base` 重新生成 catalog（需重新签名）。
- [ ] 不把签名私钥放进 GitHub Actions；如需自动化，只做“用公钥验证已上传资产”。

## 4. 版本/平台依赖

- **macOS 0.5.1 DMG 已重建并验证**（`4a41737d…`，web-dist `e4e19876…` 与 APK 一致；smoke + verify-release 22 pass/3 warn/0 fail）→ 建议随 v0.5.1 Release 一起上传，保持双平台 0.5.1。
- **0.4.1 客户端不能在线获取**：cloud 能力从 0.5.0 才有，且 0.4.1 有安装扩展 bug；在线能力只对 ≥0.5.0 生效。
- catalog 目前无 `min_workbench` 字段；现有包与 0.5.1 兼容（foundation 0.4.2 满足 requires）。未来若包要求更高版本，需加字段和客户端检查（非本版阻塞）。

## 5. 必做验收（发布前后）

- [ ] `tools/verify-capability.mjs` 本地校验 catalog/包；
- [ ] `workbench/verify-release.mjs` 校验 APK（及 DMG，若重建）；
- [ ] 发布后公网 catalog/包 200 + SHA + 签名；
- [ ] 0.5.1 真机：`/api/cloud/check`、`cloud/import`（下载+导入）、**安装/卸载/回退到相机**（0.5.0 实机只到 import，未安装）；
- [ ] 负向：断网、404、篡改 catalog/包、过期 catalog → 回退本地且不阻塞启动。

## 6. 密钥

- catalog 与 photo-enhance 用 **capability/项目 release 身份**签名；私钥在本机 `~/.config/action5-enhance/signing/release-ed25519-v1/release-private.pem`（与 `release/keys/action5-release-ed25519-v1.pub.pem` 对应）。
- `workbench/release-public.pem` 是旧 key（私钥缺失），仅继续用于 devtools-ui 旧签名；0.5.x 保持双公钥信任。
