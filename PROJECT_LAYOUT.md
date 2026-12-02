# Action5 项目路径约定（2026-12-02 整理）

## 两个目录的职责

| 目录 | 职责 | 入口 |
|---|---|---|
| `/Users/raven/dev/action5_enhance` | **产品源码、构建、当前交付物** | `README.md`、`CURRENT_STATE.md`、`artifacts/` |
| `/Users/raven/dev/action_reverse` | **研究知识库、逆向证据、原始素材、历史台账** | `AGENTS.md`、`CHANGELOG.md`、`action5/notes/` |

不要在这两个目录之外再散落新的交付物。

## 当前交付物（先看这里）

- macOS DMG：`action5_enhance/Action5-Workbench-2026-12-01-macOS.dmg`
  - 实际文件：`action5_enhance/dist/macos/Action5-Workbench-2026-12-01-macOS.dmg`
  - SHA-256 `0954e874b12f5d11b8c2eb138a9f0c186b189081ea3d5b06be5385dc6985a3a6`
- Android APK：`action5_enhance/Action5Workbench-2026-12-01.apk`
  - 实际文件：`action5_enhance/dist/android/Action5Workbench-2026-12-01-public.apk`
  - SHA-256 `a3b90b8b9b101ab8fb9b6ba8683471b8dd21dc871c3ed5f543a9dc4f371dbe91`
- 发布说明/校验：`action5_enhance/dist/release-notes/2026-12-02/`
- 交付物说明：`action5_enhance/artifacts/README.md`

```sh
open ~/dev/action5_enhance/Action5-Workbench-2026-12-01-macOS.dmg
```

## 构建目录约定

| 路径 | 内容 |
|---|---|
| `action5_enhance/dist/android` | 当前 APK；历史 APK 在 `archive/` |
| `action5_enhance/dist/macos` | 当前 DMG + 构建日志；App/runtime 中间件已清理，重建会重新生成 |
| `action5_enhance/dist/web-dist` | 共享前端构建产物 |
| `action5_enhance/dist/release-notes` | 发布说明、manifest、verify 报告 |
| `action5_enhance/archive/build-history` | 历史构建、架构记录；不放大二进制 |

## 研究资料（action_reverse）

这些是**研究证据/原始素材**，路径被台账与笔记引用，默认不移动、不删除：

- `action5/notes/`（含 13G `evidence/`）：实测证据、截图/视频/日志。
- `action5/backups/`、`action5/backup_9008/`、`action5/image/`：实验机备份与固件。
- `xiaomi14/`：小米 14 固件/解包（约 38G，主要是可重新获取的镜像）。
- `mimo_unpacked/`、根目录 Mimo APK：Mimo 逆向素材。

已做的安全清理：

- 两个路径中完全相同的 1.7G `system_b_patched.img` 做了硬链接去重（`action5/backups/2026-11-30_system_patch/system_patched.img` 与 evidence 副本）。
- 未删除任何 `notes/evidence` 文件；未删除备份、固件、台账。

## 如果还要继续瘦身

按收益从高到低，需要用户确认后执行：

1. `xiaomi14/` 约 38G 原始固件镜像（可从官方包重新解包）。
2. `action5/notes/evidence/` 约 13G 测试照片/视频（大部分是历史证据，不建议删）。
3. `action5/backups/` 约 5G、`action5/image/` 4.4G（实验机恢复依赖，建议至少保留最近一份）。
4. `mimo_unpacked/` 1.4G + 根目录 Mimo APK 1.2G。

这些都不在本次自动删除范围。
