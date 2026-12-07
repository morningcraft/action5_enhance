# Android APK 签名说明（0.5.1 讨论稿）

本文回答两件事：**为什么 MIUI 会提示“未签名/无法审核”**，以及**开源项目通常怎么给 APK 签名**。最终策略由用户决定后再实施（当前 0.5.1 APK 仍是 Android Debug 签名）。

## 1. Android 签名的基本逻辑

- Android 要求每个 APK 带一个代码签名证书；安装器/应用商店据此判断“同一应用”。
- **覆盖升级必须使用同一把签名密钥**（证书相同）；换密钥后系统会拒绝覆盖安装，只能卸载重装（app 私有数据会丢）。
- 现代 APK 会带多种签名方案：
  - v1（JAR 签名）：旧 Android 兼容；
  - v2（APK Signing Block）：Android 7+，校验整包；
  - v3（密钥轮换）：Android 9+，支持换密钥但需旧密钥授权。
- 调试构建默认使用 `~/.android/debug.keystore`（别名 `androiddebugkey`，密码 `android`，证书 `CN=Android Debug`）。**这就是当前 0.5.1 APK 的证书**（cert SHA-256 `c6136fea…`）。
- 很多国产 ROM（MIUI/HyperOS）在安装本地 APK 时会提示“未签名”“未经安全审核”“风险应用”。原因可能是：
  - 只认正式发布证书/应用商店签名，debug 证书被当作“未签名/测试包”；
  - 安装来源不是应用商店，触发安全扫描提示；
  - APK 的 v2/v3 签名与 v1 不一致或缺失（构建工具差异）。
  - **“不能审核”通常来自手机安全中心/应用商店的审核提示，不代表 APK 完全无法安装**；点“继续安装/信任”通常仍可装。若确实被拦截，先用正式 release 证书签名再试。

## 2. 开源项目通常怎么做

| 做法 | 说明 | 适合 |
|---|---|---|
| 项目专用 release keystore（最常见） | 维护者生成一把长期密钥（RSA 2048/4096，有效期 25–100 年），离线保存；CI 或本地构建用它签名；README/Release 公布证书 SHA-256 指纹 | GitHub Release 直接分发 APK 的项目（我们属于这类） |
| GitHub Actions + Secrets | 把 keystore base64 和密码放进仓库 Secrets，打 tag 时自动签名出包 | 有稳定 CI、多人协作 |
| F-Droid 签名 | F-Droid 用**自己的密钥**重新构建并签名；项目无需提供私钥，但需可复现构建/源码合规 | 想上 F-Droid 的项目 |
| 用户自签名（unsigned APK + 说明） | 发布 unsigned APK，让用户用 apksigner 自己签 | 极客向、不想保管密钥 |
| 继续用 debug 签名 | 仅测试群/内部使用；商店与部分 ROM 会提示风险 | 内测、非公开分发 |

**共同点**：私钥永不进仓库；公开的只是**公钥证书指纹**；升级必须同钥。

## 3. 给本项目的建议（方案 A）

1. 生成项目专用的 **Android release keystore**（PKCS12）：
   ```bash
   keytool -genkeypair -v -storetype PKCS12 \
     -keystore action5-release-v1.p12 -alias action5 \
     -keyalg RSA -keysize 4096 -validity 10000 \
     -dname "CN=Action 5 Enhance, O=morningcraft, C=CN"
   ```
2. 私钥文件放在仓库外（如 `~/.config/action5-enhance/signing/android-release-v1/`），做离线备份，**不要提交到 GitHub**。
3. 构建时通过环境变量签名（后续给 build.sh/Gradle 加支持）：
   - `A5_ANDROID_KEYSTORE`、`A5_ANDROID_KEY_ALIAS`、`A5_ANDROID_KEYSTORE_PASS`
   - 产出后跑 `apksigner verify --print-certs` 校验 v1/v2/v3 与证书指纹。
4. 在 README/Release Notes 公布：
   - 证书 `SHA-256` 指纹；
   - “从本版本起使用正式签名，首次安装需卸载旧 debug 版（app 私有导入记录会丢，相机侧扩展不受影响）”。
5. 测试群继续可用 debug APK；公开 Release 用 release 签名。

**代价**：更换证书后，用户不能从 debug 版直接覆盖升级，需要卸载重装一次；之后长期稳定。相机侧能力包状态不受影响。

## 4. 方案 B（不推荐作为公开方案）

保留 debug APK，仅给“默认能力包 + build.json.sig”补 capability 签名，让安装校验通过。这解决的是**能力包验签**，**不解决 APK 在 MIUI/商店的“未签名/风险”提示**。适合只发给测试群、不公开分发的场景。

## 5. 现状：0.5.1 已使用 v3.2 hybrid 正式签名

已经按方案 2 完成落地（2026-12-08）：

| 角色 | 算法 | 证书 SHA-256 |
|---|---|---|
| Legacy（v3.0，旧 Android 验证） | EC P-384 | `17c4ee2df21ada2680fbf9a51e910ee021503d33fcb48f58d64a4f5ef5ef7685` |
| Hybrid classical（v3.2 经典层） | EC P-384 | `447b3e58e2be00960e89f1b8c7d61cd2ebde40ba2bc0803698ae5a965fcc5e88` |
| Hybrid PQC（v3.2 量子层） | ML-DSA-65 | `ddf9d1b6c79ce663f7ab078b08c489421d4a2c87d8b0cfc2a78cd7bff7c41d4d` |

- 密钥/口令/lineage 位于仓库外：`~/.config/action5-enhance/signing/android-release-v1/`（目录 0700，私钥/口令 0600）；**必须离线备份**，丢失后无法覆盖升级。
- **备份副本**：`/Users/raven/dev/backups/action5_enhance/keys-2026-12-08/`（含 android-release-v1、release-ed25519-v1、README、SHA256SUMS；目录 0700/文件 0600）。该目录与主密钥目录同样禁止提交 Git/上传网盘。
- 构建要求：JDK 24+（本机 `~/tools/jdk-25.0.5.1+2`）+ Android build-tools **37.0.0**（apksigner 0.9）。
- 构建：`A5_ANDROID_SIGN=hybrid A5_VERSION=0.5.1 A5_RELEASE_DATE=2026-12-07 ./workbench/android/build.sh`；它会构建 **release（非 debuggable）** APK，用 `apksigner sign` 生成 v3.2 hybrid，并断言 v3.2/hybrid PQC signer。
- 0.5.1 产物：SHA-256 `90297a8fcb571223080cd73e3e2c3fd6625191b2754d0c489a0795676ee33344`（2,113,520 B）；`apksigner verify` v2/v3/v3.2 = true。
- **迁移**：旧 0.4.x/0.5.0/0.5.1-debug 使用 Android Debug 证书，不能覆盖升级；首次安装正式版需先卸载旧版（app 私有导入记录会丢，相机侧扩展不受影响）。
- 小米 14（Android 14/15）只验证 v3.0 经典块，hybrid 块在 Android 17+ 生效；两者都能安装同一 APK。


## 6. PQC（后量子）与 RSA/ECC：需要现在换吗？

结论：**不需要在 0.5.1 立即上 PQC，但新发布密钥不应再用 RSA 2048；应把 PQC 迁移纳入发布身份设计。** 分几点说：

### 6.1 NIST 的时间表是“弃用/禁用”，不是“RSA 2048 已被破”
- NIST IR 8547 最终版（2026-10-27）把 RSA、ECDSA、EdDSA、DH 等量子易受影响算法标为：**2030 年后弃用、2035 年后禁用**（所有密钥长度）。
- 这是为量子计算机做迁移准备，**不等于今天 RSA 2048/ECC 已被经典计算机攻破**；当前可用的密码分析没有实际破解 RSA 2048。真正的近期风险仍是**私钥泄露/保管不当**，而不是量子。
- 但对“有效期 20–30 年的 APK 签名密钥”来说，确实会跨过 2030/2035 的时间点，所以新密钥应避免 RSA 2048，并预留迁移方案。

### 6.2 Android APK 签名的 PQC 现状（2026-12）
- Android 17（API 37）引入 **APK Signature Scheme v3.2 混合签名**：一个经典密钥（RSA/EC）+ 一个 ML-DSA（PQC）密钥；Android 17+ 验 hybrid 块，旧 Android 跳过 hybrid、继续验经典块，**向后兼容**。
- 但 v3.2 要求**新的经典密钥**（不能复用旧密钥），且需要支持 v3.2 的 build-tools/apksigner（本机当前 build-tools 35.0.0 不够）。
- 我们的 APK 还要在 Android 13/14/15 的小米 14 等设备上安装；这些设备只会走经典签名路径，PQC 块不会被使用。
- 因此：**0.5.1 用经典签名完全够用**；PQC 是发布身份设计问题，不是本轮测试的阻塞项。

### 6.3 对发布密钥的具体建议
1. **不要 RSA 2048**。若走经典路线，用 **RSA 4096**（兼容性最好）或 **EC P-384**（Android 支持；若在意 NSA 对 P-256 的提示，用 P-384/P-521）。
2. 如果希望一次到位：生成“发布身份 v1” = **EC P-384 经典密钥 + ML-DSA-65 密钥**，用 Android 17 build-tools 的 apksigner 做 v3.2 混合签名；旧设备仍可安装（验经典块），新设备获得 PQC 保护。代价：要升级 SDK/build-tools，并在 Android 17 设备/模拟器上验证。
3. 如果暂不升级工具链：先发经典 release 密钥；将来上 hybrid v3.2 时按 Android 要求换新经典密钥（用户需卸载重装一次）。**不要用 debug 密钥冒充 release**。
4. 能力包签名目前是 **Ed25519**，同样属于量子易受影响算法；后续可迁移到 ML-DSA 或混合签名，但需要 App 端验签库支持，放在 PQC 第二阶段，不影响 0.5.1。

### 6.4 给 0.5.1 / 小米 14 测试的结论
- 0.5.1 已经是 **v3.2 hybrid 正式签名**（EC P-384 + ML-DSA-65），不再使用 debug 证书；小米 14（Android 14/15）会验证 v3.0 经典块，正常安装；Android 17+ 额外验证 hybrid 块。
- 小米 14 测试前若装有旧 debug 版，先卸载（签名证书不同，不能覆盖）；安装正式 0.5.1 后再测安装/卸载/回滚。
- 由于没有 Android 17 设备，本机已用 `apksigner verify` 断言 v3.2/hybrid PQC 结构；原生 Android 17 验证留作后续兼容性验收项。
- 参考：Android 17 hybrid APK signing（v3.2）官方说明；NIST IR 8547（2026-10-27 最终版）。

