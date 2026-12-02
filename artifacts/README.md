# 当前交付物（canonical artifacts）

这里只放**当前要交付/测试的文件**；构建产物仍在 `dist/`，但同一版本只保留一个发布文件。

## 最新：0.4.0（2026-12-01）

- macOS DMG：`Action5-Workbench-0.4.0-2026-12-01-macOS.dmg`
  - `dist/macos/Action5-Workbench-0.4.0-2026-12-01-macOS.dmg`
  - SHA-256 `5193475ebda9619be794f6f38f8522b0a34f0eea9c045d65b987f56ccff29755`
  - `CFBundleShortVersionString=0.4.0`
- Android APK：`Action5Workbench-0.4.0-2026-12-01-public.apk`
  - `dist/android/Action5Workbench-0.4.0-2026-12-01-public.apk`
  - SHA-256 `d79628aedfcf7cf71ef6743513123a174df238a66bcd35737d6dc60975156203`
  - `versionName=0.4.0`，`versionCode=202612010`；内置 loader，候选 ABL 由机内 stock 现场派生

仓库顶层符号链接：

```sh
open ~/dev/action5_enhance/Action5-Workbench-0.4.0-2026-12-01-macOS.dmg
```

校验：

```sh
cd ~/dev/action5_enhance
shasum -a 256 \
  Action5-Workbench-0.4.0-2026-12-01-macOS.dmg \
  Action5Workbench-0.4.0-2026-12-01.apk
```

## 命名规则

- `-ablderive`：构建脚本内部旧命名，已不再作为交付文件。
- `-public`：可直接分发的公开 APK；Android 构建脚本现在直接输出这个文件名。
- 日期只作外发标记；应用版本号是 `0.4.0`。

## 目录约定

- `dist/`：构建脚本输出；`dist/android`/`dist/macos` 只保留当前版本。
- `artifacts/`：当前交付物入口；不放历史版本。
- `archive/build-history/`：历史构建记录与哈希，不保留大二进制。
- `/tmp/a5-old-artifacts/`：本次清理出的旧日期构建（临时，可删）。
