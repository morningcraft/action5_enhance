# 0.5 规划：能力包上云 + 宿主只留基础包

日期：2026-12-02  
状态：**规划，不开始改发布链**。先定包源策略和目录合同，再拆 Agent。

## 目标

把“改一个 photo-enhance 就重打 APK/DMG”改成：

- 宿主只带 **Foundation + a5CLI 的一个本地版本**；
- photo-enhance、devtools-ui 及后续能力全部走线上目录；
- 实际安装时优先线上；线上读不到、或线上版本与本地一致时，用本地；
- 线上更新只发签名包 + catalog，不再重打两个宿主；
- 仍保留离线导入和本地 fallback。

## 包源优先级

对每个包做统一解析：

```text
online = 读取并验签 catalog，筛选 profile / host / 依赖
local  = 宿主内随包版本（只保留 Foundation、a5CLI）

if online 不可用 / 验签失败 / profile 不匹配:
    用 local
elif online.version > local.version:
    用 online
elif online.version == local.version:
    用 local
else:  # 线上更旧
    用 local，不降级
```

补充规则：

- 线上包必须同时通过 catalog 签名 + 包 SHA-256 + 包 Ed25519 签名；
- 线上包版本不得低于已安装版本，除非用户显式回退；
- Foundation 更新必须先检查宿主兼容性；不兼容时只提示，不自动装；
- 所有安装仍需用户确认；
- 线上不可达不阻塞启动，先用本地；
- 本地文件导入仍是独立入口。

## 宿主与云端

```text
APK/DMG 内置：
  Foundation 0.4.x（一个版本）
  a5CLI 0.4.x（一个版本）
  离线 fallback、公钥、catalog 解析器

线上：
  packages.morningcraft.cc/catalog.json
  packages.morningcraft.cc/catalog.json.sig
  packages.morningcraft.cc/packages/<id>-<version>-<profile>.tar.gz
  packages.morningcraft.cc/packages/....sig
```

可选包不再放进 APK/DMG 的 `optional` 目录；DMG 的能力包目录可以保留说明/离线导入示例，但不作为默认来源。

## catalog 合同

```json
{
  "schema": 1,
  "generated_at": "2026-12-02T14:00:00Z",
  "profile": "ac204-b4deabe-5.15.123-ab602",
  "channel": "stable",
  "host_min": "0.4.0",
  "packages": [
    {
      "id": "photo-enhance",
      "version": "0.4.4",
      "requires": {"foundation": ">=0.4.1,<0.5.0"},
      "url": "packages/a5-photo-enhance-0.4.4-ac204-b4deabe-5.15.123-ab602.tar.gz",
      "sha256": "94de0113...",
      "signature": "packages/....tar.gz.sig",
      "size": 200421,
      "notes": "LUT 文件名优先，避免 CUBE TITLE 污染"
    }
  ]
}
```

- catalog 使用项目 Ed25519 签名；
- URL 只允许相对路径，禁止跳到任意域；
- 包大小、解压大小、member 数量沿用现有 package loader 上限；
- catalog 可缓存，但缓存内容也要验签；ETag 只减少流量，不作信任依据。

## 分阶段

### 第一期：静态目录 + 手动检查

- R2 上传 catalog/包/签名；
- Android PackageService / macOS package bridge 增加 `catalog` 解析；
- 扩展包页增加“检查能力包更新”；
- 解析优先级按上面的规则；
- 本阶段不自动下载，只显示可更新并让用户点安装。

### 第二期：下载缓存与离线

- 下载到本地 cache，校验后复用现有 `plan/apply`；
- 网络失败保留旧版本；
- 缓存损坏自动重下；
- 首启离线仍用本地 Foundation/a5CLI。

### 第三期：灰度与撤回

- catalog 按 host/profile 返回不同版本；
- 包撤回/最低宿主版本；
- 发布脚本：构建 → 签名 → 上传 → catalog 更新；
- 统计下载/安装成功率（不采集用户内容）。

## 代码拆分

| 层 | 要改 | 不碰 |
|---|---|---|
| catalog 生成/发布 | 新脚本、签名、R2 布局 | 不改包内容 |
| Android | `PackageService.available/plan/apply` 的源解析、下载缓存 | 不改 USB/EDL |
| macOS | `package_bridge.available`、`local-server` catalog/缓存 | 不改 prep/EDL |
| UI | 来源标识、检查更新、版本/兼容提示 | 不改现有安装生命周期 |
| 测试 | 线上不可用/同版本/新版本/旧版本/坏签名/坏 profile/缓存损坏 | — |

## 验收矩阵

必须覆盖：

- 线上不可达 → 本地安装成功；
- 线上版本 == 本地 → 选本地；
- 线上版本 > 本地 → 选线上；
- 线上版本 < 本地 → 不降级；
- 线上包签名坏 / SHA 不符 / profile 不符 → 拒绝并保留本地；
- Foundation 依赖不满足 → 拒绝并提示；
- 下载中断/缓存损坏 → 重试或回退；
- 离线首启 → 仍可安装本地基础包；
- Android 与 macOS 同一 catalog 结果一致；
- 安装后扩展页版本与实际 active-packages 一致。

## 不做什么

- 不把 Foundation 当普通可无脑热更的包；先做兼容性门槛；
- 不自动安装、不静默降级；
- 不让 catalog 指向非 morningcraft 域；
- 不在第一期就做复杂灰度/统计；
- 不把个人主页和包目录混成一个不可维护的巨型应用。

## 下一步

1. 确认 catalog 合同与包源优先级；
2. 先写发布脚本 + 静态 catalog（可离线测试）；
3. 再并行改 Android/macOS 解析器；
4. 最后做 UI 和双端验收；
5. 0.4.1 先修完当前 bug，不把 0.5 改动混进这次发布。
