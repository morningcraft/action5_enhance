# 当前交付物（canonical artifacts）

这里只放**当前要交付/测试的文件**，构建目录 `dist/` 仍然是构建脚本的落点。

## 最新

- macOS DMG：`Action5-Workbench-2026-12-01-macOS.dmg`
  - `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg`
  - SHA-256 `0954e874b12f5d11b8c2eb138a9f0c186b189081ea3d5b06be5385dc6985a3a6`
  - 内置 Python `edlclient 3.62` / `colorama 0.4.6`，无需外装 Python 依赖
- Android APK：`Action5Workbench-2026-12-01-public.apk`
  - `dist/android/Action5Workbench-2026-12-01-public.apk`
  - SHA-256 `a3b90b8b9b101ab8fb9b6ba8683471b8dd21dc871c3ed5f543a9dc4f371dbe91`
  - 内置 loader，候选 ABL 由机内 stock 现场派生

仓库顶层也放了同名符号链接，方便 Finder 直接打开：

```sh
open ~/dev/action5_enhance/Action5-Workbench-2026-12-01-macOS.dmg
```

校验：

```sh
cd ~/dev/action5_enhance
shasum -a 256 Action5-Workbench-2026-12-01-macOS.dmg Action5Workbench-2026-12-01.apk
```

## 目录约定

- `dist/`：构建脚本输出；`dist/android`/`dist/macos` 只保留当前与最近里程碑。
- `artifacts/`：给人看的当前交付物入口；不放历史版本。
- `archive/build-history/`：被清理的历史构建记录与哈希，不保留大二进制。
- `dist/release-notes/`：发布说明、校验报告、发布清单。
