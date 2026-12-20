# Workbench 图文教程 · 验证记录（2026-12-20，普通用户版修订）

本次修订基于用户反馈：去掉普通用户读不懂的技术名词、loader / SHA 对照 / 路线等操作，把文字改短；补充“颜色信号”小抄；20 张界面截图全部叠加黄色高亮框和编号。首版记录（03dd5d5）的旧截图与旧文案已被本次提交替换。

## 交付

- 页面：https://download.morningcraft.cc/action_enhance/workbench/tutorial/
- 源码：`docs/tutorial/` 30 个文件；同目录 `manifest.json` 有逐文件 SHA-256 / 字节数。
- 20 个可放大界面图（19 张流程状态 + 1 张相机 LUT 菜单）+ 4 个现场实拍 SVG 占位 P1–P4。
- 删除旧截图 `assets/macos-02b-route-materials.png`（Cloudflare 对象已删除、页面不再引用）。
- 新增 `android-03b-write-complete-guide.png`、`android-06b-extension-packages.png` 两张补充图。

## 普通用户化修改

- 删除 Firehose loader、自研工程路线、Images 目录、SHA-256 值、产品 profile、web_dist 等说明；正文 `body.innerText` 不含这些词（自动化检查 false）。
- 首页改成“照着图走，第一次也能装好”；增加颜色小抄：绿色=可以继续、转圈/浅蓝=等一下、黄色=先别继续、红色=没成功；专门提示“绿色普通 USB 已连接 ≠ 9008”。
- 每张界面图都有黄色框 + 数字（1、2…）与对应的图注清单；说明文字使用短句。
- 仍保留 4 个 P1–P4 现场实拍占位（等用户提供原图后替换）。

## 本地验证

- Chrome headless + playwright-core，1440×1000：`scrollWidth=1440`，20 个 `.shot-zoom`、4 个 `.photo-slot`、25 个 img 元素；无 console error，无重复 id，无缺失本地资源，无失效内部锚点。
- lightbox：点击第一张截图可打开，Escape 可关闭。
- 390×844 (isMobile)：innerWidth=390，scrollWidth=390。
- HTMLParser：引用的本地图片和 CSS/JS 均存在。

## 公网验证（Cloudflare）

- https://download.morningcraft.cc/action_enhance/workbench/tutorial/ → 200；`h1` 为「照着图走，
第一次也能装好。」。
- 20 个 `.shot-zoom`、4 个 `.signal` 颜色卡、4 个 `.photo-slot`。
- 把所有图片改 eager、滚完整页并等待加载：broken=[]，console error=[]；点击第一张图 dialog 可打开、Esc 可关；桌面无横向溢出；移动 390 innerWidth=scrollWidth。
- R2 列表：tutorial/ 共 31 个对象 = 30 个文件 + 1 个裸目录 index 对象；旧 `macos-02b-route-materials.png` 已不存在。
- 抽查 `assets/macos-03-waiting-boot.png` 200（242706 B，下载 2.2s）；此前一次非常多次的快速请求出现过临时 000/403，等待后正常。以上最终验证以 Playwright 成功加载与 R2 对象清单为准。

## 未做 / 边界

- 未改应用代码、未接真机、未写相机；截图由实际 Workbench 前端 + 本地 fixture / mock 状态生成。
- 黄框与编号是后期叠加的标注，不是原界面。截图内示例序列号 A1B2C3D4。
- 4 个现场实拍仍是 SVG 占位，等用户提供照片后替换。
