# 在线能力包目录（packages.morningcraft.cc）建议

日期：2026-12-02  
结论：**应该做，而且这是当前“每改一次 photo-enhance 就重打 APK + DMG”的直接解法。** 但不要只放几个裸 tar.gz 链接，要做成带签名的能力目录。

## 现状为什么痛

现在 APK/DMG 把 `photo-enhance`、`devtools-ui` 当作宿主资源打包：

- 改一个 LUT 开关 → 重新构建 Android APK；
- 同时重新构建 macOS App/DMG；
- 两个安装包都要重新分发；
- 用户还要重新下载 100MB DMG / 数十 MB APK。

能力包本身只有约 200KB，却被绑在 100MB 宿主里，更新成本完全不成比例。

## 推荐结构

```text
https://packages.morningcraft.cc/action5/v1/catalog.json
https://packages.morningcraft.cc/action5/v1/catalog.json.sig
https://packages.morningcraft.cc/action5/v1/packages/a5-photo-enhance-0.4.4-....tar.gz
https://packages.morningcraft.cc/action5/v1/packages/....tar.gz.sig
```

`catalog.json` 示例：

```json
{
  "schema": 1,
  "generated_at": "2026-12-02T13:00:00Z",
  "profile": "ac204-b4deabe-5.15.123-ab602",
  "channel": "stable",
  "host_min": "0.4.0",
  "packages": [
    {
      "id": "photo-enhance",
      "version": "0.4.4",
      "requires": {"foundation": ">=0.4.1,<0.5.0"},
      "url": "packages/a5-photo-enhance-0.4.4-....tar.gz",
      "sha256": "94de0113...",
      "signature": "packages/....tar.gz.sig",
      "size": 200299,
      "notes": "LUT 菜单空 last-style 默认开启修复"
    }
  ]
}
```

- `catalog.json` 用项目 Ed25519 私钥签名；
- 每个能力包继续单独签名；
- 客户端**双重校验**：catalog 签名 + 包哈希/包签名；
- `url` 只允许相对路径，禁止 catalog 指向任意外站。

## 客户端流程

1. App/DMG 启动时先用内置包，保证离线可用；
2. 用户点“检查能力包更新”或后台低频检查 catalog；
3. 过滤：
   - profile 必须匹配；
   - host 版本满足；
   - foundation 依赖满足；
   - 只接受稳定 channel；
4. 下载到缓存，校验大小/哈希/签名；
5. 复用现有 `plan/apply` 包生命周期安装；
6. 失败保留旧版本，可回退；
7. 保留本地文件导入作为离线/私有包入口。

## 安全边界

- HTTPS + 固定域名；
- 公钥固定在 App，不随 catalog 下发；
- 包大小/解压后大小上限沿用现有 package loader；
- 拒绝路径穿越、重复成员、未知 profile；
- 版本只能升不能静默降级（显式回退除外）；
- 不自动安装，必须用户确认；
- catalog 可缓存 ETag，但不能绕过验签。

## 分阶段

### 阶段 1（低成本，建议先做）

- 发布静态 catalog + 签名包到 R2；
- App 加“检查更新”按钮；
- 手动下载/安装；
- 先只迁 `photo-enhance` / `devtools-ui`，Foundation/a5CLI 继续随宿主。

### 阶段 2

- 启动时后台检查；
- 缓存/断点/失败回退；
- 显示已安装/最新版本；
- 可选 channel（stable/beta）。

### 阶段 3

- Cloudflare Worker 动态 catalog（按 App 版本/profile 返回）；
- 下载统计、灰度、撤回；
- 包发布 CI：构建 → 签名 → 上传 → catalog 更新。

## 对现有发布的影响

- 0.4.1 仍建议先修完 Android/macOS 这轮 bug，并重打一次 APK/DMG；
- 0.5.x 起可以把 optional 包从宿主移除或只保留离线 fallback；
- 以后 `photo-enhance` 小版本只需发布约 200KB 包 + catalog，不再重打两个宿主；
- 宿主版本只跟 UI/API/固件兼容性走，发布频率大幅下降。

## 建议

**值得做，优先级高于继续往宿主里塞更多能力包。** 现有 R2/Cloudflare 自定义域已经具备条件；先做阶段 1 即可验证真实更新链，不需要一次做完整自动更新系统。
