# Action 5 Enhance 0.4.0 开源发布与测试群交接

日期：2026-12-02（外发标记 2026-12-01）
状态：**开源发布暂告一段落，等待测试群深刷线到货后的反馈**

## 1. 已发布

- GitHub 公开仓库：https://github.com/morningcraft/action5_enhance
- Release：https://github.com/morningcraft/action5_enhance/releases/tag/v0.4.0
- 版本：Workbench **0.4.0**
- 外发日期：**2026-12-01**
- 源码 tag：`v0.4.0`

产物：

| 平台 | 文件 | SHA-256 |
|---|---|---|
| Android | `Action5Workbench-0.4.0-2026-12-01-public.apk` | `d79628aedfcf7cf71ef6743513123a174df238a66bcd35737d6dc60975156203` |
| macOS | `Action5-Workbench-0.4.0-2026-12-01-macOS.dmg` | `5193475ebda9619be794f6f38f8522b0a34f0eea9c045d65b987f56ccff29755` |

平台元数据：

- Android：`versionName=0.4.0`，`versionCode=202612010`（内部单调构建号，保留从旧测试 APK 升级的路径）
- macOS：`CFBundleShortVersionString=0.4.0`，`CFBundleVersion=1`
- 两者共用同一份 `web-dist`，`verify-release` 20 pass / 4 warn / 0 fail

## 2. 分发

Cloudflare R2：

- Bucket：`morningcraft-resource`
- 自定义域名：`download.morningcraft.cc`
- 已上传目录：`action_enhance/`
- 公开访问已启用；下载不需要 Cloudflare 账号

直链：

- https://download.morningcraft.cc/action_enhance/Action5Workbench-0.4.0-2026-12-01-public.apk
- https://download.morningcraft.cc/action_enhance/Action5-Workbench-0.4.0-2026-12-01-macOS.dmg

已实测下载并校验 SHA-256 与 Release 一致。Cloudflare 控制台里的 `blob:` 下载地址是临时地址，不能外发。

## 3. README 与品牌

- 中文 README：`README.zh-CN.md`
- 英文 README：`README.md`
- 大标题统一为 **Action 5 Enhance**，开头先说明仓库是能力挖掘与扩展全集，不是单个 App
- 已释放能力：Workbench / Foundation / photo-enhance / a5CLI / devtools-ui
- 截图：`docs/images/workbench-desktop.png`、`workbench-mobile.png`、`camera-lut-menu.png`
- 图标与导出：`branding/`（SVG、PNG 16–1024、icns、ico、Android mipmaps、social preview、manifest）

## 4. 测试群

目前有 **3 位**群友愿意配合测试，均在购买深刷线。

等待反馈时重点确认：

- 深刷线到货后能否进入 9008；
- 手机端解锁/写入是否成功，失败时页面/日志是否可读；
- 写入后是否按引导换普通 USB 3 数据线并成功验证 Root；
- macOS 端首次打开、Gatekeeper、USB 权限；
- 能力包安装/回退、拍照 LUT 导入路径 `A5Enhance/LUT/` 与重启扫描；
- 线材差异（USB 2 线已知会导致 Android control transfer 失败）。

收到反馈后再决定是否做 0.4.1 修复版，不预先承诺。

## 5. 待办

- [ ] **B 站视频**：同步做一期项目介绍/上手视频（待脚本、录屏、截图与发布）。
- [ ] CI：GitHub Actions workflow 仍因 `workflow` scope 未补；不阻塞发布。
- [ ] 测试群反馈收集与归类。
- [ ] 若需要，补一个 Cloudflare Pages 落地页（当前 README/Release 链接可用，不阻塞）。

## 6. 本轮边界

- 本轮没有连接相机、没有写分区、没有改相机状态。
- 公开 APK 仍为 debug 签名；macOS 仍为 ad-hoc 未公证。
- 公开 EDL/loader 的分发风险由发布方承担，已按用户决定执行。
- Contributors 页面仍可能显示旧的 `action5` 缓存；提交作者已改为 `morningcraft`，属于 GitHub 缓存问题。
