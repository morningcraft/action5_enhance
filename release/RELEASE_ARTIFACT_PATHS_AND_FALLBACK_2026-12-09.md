# 发布路径、Cloudflare 兜底与 Workbench 多语言（2026-12-09）

状态：方案与代码入口；本轮不发布、不改已签线上 catalog。

## 1. 当前问题

- Workbench 目前只有中文，没有系统语言识别，也没有中英文切换。
- 扩展在线目录主源是 GitHub Release，第二源仍是 GitHub raw；Cloudflare 主机虽在 URL 白名单中，但不会作为目录兜底主动尝试。
- Cloudflare 现有路径按版本平铺，没有把 Workbench 版本和各扩展版本拆成独立、可长期迭代的路径。
- 发版没有强制 GitHub + Cloudflare 双发。

## 2. 目录兜底顺序

扩展目录检查顺序：

1. GitHub Release latest catalog
2. Cloudflare catalog（新增）
3. GitHub raw catalog（保留）

目录和 .sig 必须成对来自同一源；签名/过期校验失败不会继续使用该源内容。全部失败时退回本地缓存并标记 stale。

代码：

- workbench/cloud-catalog.mjs：CLOUDFLARE_CATALOG_URL、CLOUDFLARE_BASE_URL
- workbench/cloud-source.mjs：默认 catalogUrls 顺序
- workbench/cloud-source.test.mjs：GitHub 失败 -> Cloudflare 成功测试

## 3. 路径规范

Cloudflare 主机：download.morningcraft.cc

### Workbench 本体

~~~text
https://download.morningcraft.cc/action_enhance/workbench/<version>/<asset>
https://download.morningcraft.cc/action_enhance/workbench/latest/<asset>
~~~

### 扩展包

~~~text
https://download.morningcraft.cc/action_enhance/extensions/<id>/<version>/<asset>
https://download.morningcraft.cc/action_enhance/extensions/<id>/latest/<asset>
~~~

每个扩展的版本目录只增不改；同版本不可覆盖，新版新增目录。

### Catalog

~~~text
https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json
https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json.sig
~~~

### GitHub 对应路径

~~~text
Workbench:   releases/download/v<version>/<asset>
Catalog:     releases/latest/download/catalog.json
扩展独立标签: releases/download/ext-<id>-v<version>/<asset>
兼容合并标签: releases/download/v<release>/<asset>
~~~

catalog 生成器同时写入合并 release、独立扩展标签、Cloudflare 版本目录三类 URL。

## 4. catalog 生成器

tools/build-cloud-catalog.py 新增：

~~~text
--cloudflare-base https://download.morningcraft.cc/action_enhance
--github-extension-tag-template "ext-{id}-v{version}"
~~~

包 urls 顺序：

1. GitHub 合并 release
2. GitHub 独立扩展 tag
3. Cloudflare 版本目录

tools/build-cloud-release.py 新增 --cloudflare-base。urls 上限为 4，catalog 不写 Cloudflare latest 包路径，latest 仅作为人工/落地页别名。

## 5. 发版准则

1. 构建并签名 Workbench APK/DMG 和各扩展包。
2. GitHub：发 Workbench 主 release；为每个扩展发独立 tag ext-<id>-v<version>；保留合并 release asset。
3. Cloudflare R2：上传 workbench/<version>/ 和 latest/；扩展上传 extensions/<id>/<version>/ 和 latest/；上传 catalog/v1/catalog.json + .sig。
4. 用 build-cloud-catalog.py 生成并签名 catalog；确认三类 URL 正确。
5. 公网验证：GitHub catalog 可达且签名通过；临时阻断 GitHub 后 Cloudflare 仍能检查更新；每个扩展两个源 SHA-256 一致；旧版本目录不覆盖。
6. 记录 catalog SHA、release tag、Cloudflare 路径到 release/ 回执。

## 6. Workbench 多语言

- 默认语言：navigator.language 以 zh 开头 -> 中文，否则英文。
- 顶栏语言按钮：中文界面显示 EN，英文界面显示 ZH；localStorage 持久化。
- 静态 DOM 和动态插入文本通过 MutationObserver 翻译；未知动态字符串保留原文（错误诊断可能仍为中文，后续补词典）。
- 入口 workbench/web/i18n.js；app.js import 并 initI18n；build-web-dist 包含 i18n.js。

## 7. 本轮不做

- 不发布新版本，不改已签线上 catalog。
- 不把 photo-enhance 实验分支合入 Workbench 发布分支。
- 不实现 GPU/QNN/DSP 加速。
- 暂不实现 Workbench 自动替换自身安装包；先就绪路径与 catalog，自更新器后续单独做。
