# macOS 端同类问题审计（2026-12-02）

对象：公开 0.4.0 DMG 与当前源码。结论：**Android 这轮发现的问题，macOS 有一半以上同样存在，且当前 DMG 还是旧包。**

## 直接同源的问题

| 问题 | Android 状态 | macOS 状态 | 处理 |
|---|---|---|---|
| 照片 LUT 默认 Off | APK 带 0.4.1；0.4.2 修复不彻底；0.4.3 已真机通过 | DMG 内仍带 **photo-enhance 0.4.1** | 已准备 0.4.3 包，DMG 需重建 |
| 随包能力要手动“导入”才能勾选 | 已改为直接 available | `package_bridge.available()` 仍只读 imports；同样要手动导入 | 已在 `local-server.mjs` 加启动时自动导入随包 optional |
| 设备状态/扩展包模式切换不明显 | 已改 | DMG 内 web 还是旧版 | 重建 DMG 后生效 |
| Root/扩展包状态不自动刷新 | 已改 | DMG 内 web 还是旧版 | 重建 DMG 后生效 |
| 诊断提示太长 | 已改 | 共享 web，DMG 旧版 | 重建 DMG 后生效 |
| 9008 写入 serial 提取 | 已改为后端 `target_serial` | Mac 的 `prepare.state.serial` 通常有效；共享 web 修复已覆盖 fallback | 重建后用 Mac 真机再验 EDL 写入 |
| 安装后等待/重连提示 | 已改 | 共享 web，DMG 旧版 | 重建 DMG 后生效 |

## macOS 特有/不适用

- **C to C 主从提示**：仅 Android App 需要，macOS 不显示。
- **诊断文件路径**：macOS 用浏览器下载能力（`download=true`），不走 Android `Android/data` 路径；没有同样难找问题。
- **macOS 代码签名/公证**：仍是 ad-hoc，未公证；与本次 LUT 修复无关，但发布前需决定。
- **macOS Developer ID/包签名**：DMG 内包是项目 Ed25519 签名；App 本身仍未 Developer ID 签名。

## 当前 DMG 的实证

`dist/macos/Action5 Workbench.app` 内：

```text
a5-photo-enhance-0.4.1-...tar.gz
web/app.js 不含 target_serial / writeTargetSerial / C to C / mode-tabs-label / last_raw_error
local-server.mjs 默认 label 还是 1.1.0-rc.1
```

所以不能把 0.4.0 DMG 当作已包含 Android 修复的版本。

## 本轮已做

- `package_bridge` 同源问题：`local-server.mjs` 启动时自动导入 DMG 内 `optional` 的签名包（仅当 DMG 版本高于已导入版本），让复选框直接可用；失败只警告，不阻塞启动。
- 0.4.3 photo-enhance 包已放入 `dist/workbench-acceptance/optional`。
- 共享 web 修复已在工作树；重建 DMG 后才会进入 App。

## 仍需做

1. 用当前源码重建 DMG（包含 0.4.3 + 新 web）。
2. macOS 真机验证：
   - 首次打开、Gatekeeper；
   - 扩展包直接勾选/安装；
   - 9008 写入 serial；
   - 安装后状态刷新。
3. 决定 macOS 签名/公证策略。

## 在线能力包目录建议

当前“每次 photo-enhance 更新都要重打 APK + DMG”的根因是**能力包被当成了宿主资源**。建议把可选能力包迁移到在线目录：

- 宿主只带 Foundation/a5CLI（或保留一份离线 fallback）；
- `packages.morningcraft.cc` / R2 发布 `catalog.json` + 签名包；
- App/DMG 拉取 catalog、验签、校验 profile/版本、缓存、安装；
- 仍保留本地导入离线包；
- 宿主只在 UI/API/兼容性变化时发版。

这样 photo-enhance 更新只需发布一个签名包 + catalog，不用重打两个安装包。
