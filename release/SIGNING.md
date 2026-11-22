# 项目发行签名与密钥保管

本项目的包、发行清单与回滚方案使用独立长期 Ed25519 身份。公开身份见 [公钥](keys/action5-release-ed25519-v1.pub.pem) 和 [描述](keys/action5-release-ed25519-v1.json)。指纹字段 `public_key_spki_sha256` 是公钥 SPKI DER 的 SHA-256；不是私钥摘要，也不同于 native 安装账本使用的 canonical PEM 文件摘要。

私钥由操作者在仓库外本机受限目录保管：目录0700、私钥0600。没有上传，不进入Source/Workbench/DMG/回滚包。发行身份描述只允许明确公开字段，重复或额外字段均拒绝。`tools/signing_identity.py inspect` 只输出公开身份和保管状态；已有身份不会被create覆盖。

默认位置为用户配置目录 `~/.config/action5-enhance/signing/release-ed25519-v1`。这是本机受限文件保管，不宣称已进硬件密钥库或已做异地备份；备份应另外加密离线保存。密钥轮换用新目录/新key_id，保留旧公钥以验证历史包，不覆盖旧候选。

正式候选构建必须使用干净源码、明确基线、外部私钥/公钥/身份文件；禁止隐式生成一次性密钥。一次性签名仅在明确的 `--ephemeral-review` 中允许，不能当作项目发行身份。示例命令从完整源码仓执行：

```sh
python3 tools/build-candidate.py --zig /path/to/zig --version 1.1.0-rc.1 \
  --packages dist/sdk-sd4 --baseline release/native-sdk-baseline-0.5.1.json \
  --output dist/sd4/Action5-1.1.0-rc.1 \
  --signing-private-key /outside-repository/release-private.pem \
  --signing-public-key /outside-repository/release-public.pem \
  --signing-identity /outside-repository/identity.json \
  --native-package /new-directory/sdk-example-preview-marker-0.1.0.tar.gz \
  --rollback-baseline dist/m6/Action5-1.0.0-rc.5 \
  --rollback-public-key dist/m6/Action5-1.0.0-rc.5/release-public.pem
python3 tools/verify-candidate.py dist/sd4/Action5-1.1.0-rc.1 \
  --public-key release/keys/action5-release-ed25519-v1.pub.pem
```

验证时公钥来自独立可信位置，不能只信候选自带公钥。发布身份文件、全部文件哈希、单包签名、回滚新旧签名链及资源排除都须通过。私钥不用于篡改负向测试；负向测试使用独立临时测试身份。

这里的正式签名是**项目级包/清单 Ed25519 签名**。macOS Developer ID 代码签名与公证尚未进行，并在发行清单单独标为 `not-performed`；这两类签名不能混称。已签候选只证明来源/完整性，不代表目标Linux运行、机内GUI/画面、性能或公开许可审查全部通过。本候选仍为离线验收版本，未公开发布，真实适配器开关保持关闭。
