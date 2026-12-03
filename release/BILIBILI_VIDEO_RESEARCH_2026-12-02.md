# B 站项目视频 · AI 辅助工具调研与试做计划

日期：2026-12-02  
用途：Action 5 Enhance 的 5–10 分钟中文 B 站介绍/上手视频（macOS/Android 录屏、相机实拍、LUT 对比、口播）。

> 结论来自桌面调研（子 Agent），未逐项付费实测；价格/版本按 2026-12-02 页面快照，发布前需复核。

## 1. 先纠正 HyperFrame

用户听到的“HyperFrame”大概率是 **HeyGen HyperFrames**（带 s）：

- 官方仓库：https://github.com/heygen-com/hyperframes
- 官网/Studio：https://hyperframes.studio/
- 定位：**开源 HTML→MP4 渲染框架 + Studio 编辑器 + Agent skills**
- 不是 AI 视频生成器，也不是传统 NLE。

**结论：值得用，但只做“包装层”。**

适合：5 秒片头、章节卡、参数对比图、LUT 原理示意、UI 标注。  
不适合：5–10 分钟主剪辑、从长录屏里做取舍/节奏。

替代/补充：

- **Remotion**：同为代码→视频，更成熟；公司使用需付费。
- **剪映 Hub**：中文分镜→生成→多轨剪辑，一体化但闭源。
- **Canva**：封面/标题卡最快。
- After Effects：最强动效，时间成本最高。

## 2. 推荐工作流（低成本优先）

| 环节 | 推荐 | 备注 |
|---|---|---|
| 脚本 | DeepSeek / 豆包 | 中文口播稿；事实人工核 |
| macOS 录屏 | Screen Studio（付费）或 OBS（免费） | 自动缩放/平滑光标 |
| Android 录屏 | scrcpy | 真机镜像，免费 |
| 口播 | **自己录** + 剪映“智能剪口播” | 技术名词/情绪/可信度，AI 不适合替代 |
| 配音草稿 | 豆包语音 / MiniMax | 成本低，用来卡时间点 |
| B-roll | 能实拍就实拍；概念镜头用可灵付费档 | 免费档通常不可商用；AI 不能演真实产品 |
| 字幕 | 剪映 / 必剪 | 中文识别稳，B 站生态顺 |
| 剪辑/调色 | 剪映粗剪 + DaVinci Resolve 免费版 | LUT/分屏对比用 Resolve |
| 包装 | HyperFrames（限时 2–3 小时）或 Canva | 片头/章节卡/参数图 |
| 封面 | 真实截图 + 大字标题（必剪/Canva） | 不用 AI 人脸 |

**预算**：

- ¥0–150：OBS + scrcpy + 必剪/剪映 + Resolve 免费 + 自己配音
- ¥300–500/月：Screen Studio + 剪映会员 + 可灵黄金 + HyperFrames Pro
- ¥1500+/月：不如把预算给真人配音；AI 工具边际收益低

## 3. 视频生成现状（2026-12）

- **Sora 已停运**：网页/应用 2026-04-26，API 2026-09-24；不要再列入选项。
- 国内可用：可灵 4.0、即梦 Seedance、MiniMax H3、Vidu、Wan 2.6。
- 海外：Veo 3.1 / Gemini Omni、Runway Gen-4.5；大陆通常需要海外账号/支付。
- 免费档大多**不可商用/带水印**；B 站创作激励、广告、充电属于商业用途，需买最低付费档。
- AI B-roll 只能做抽象概念/转场/片头氛围，**不能演产品界面、设备、接口、固件版本**。

## 4. 不建议用 AI 的部分

- 产品操作步骤/界面状态：真实录屏。
- 真实设备、接口、日志、版本号：实拍/截图。
- LUT 前后对比：同帧、同曝光、同白平衡、同输出；Resolve 分屏。
- 技术结论、性能数据、价格/日期：逐条对官网并标日期。
- 主口播数字人：技术区信任度低；如用必须明确标注。

## 5. 合规

- AI 生成内容需显式/隐式标识（《人工智能生成合成内容标识办法》，2025-09-01 施行）。
- B 站发布时按投稿页勾选“含 AI 生成内容”；用了 AI 画面/配音/数字人就应标注。
- 音乐/字体/影视片段需授权；优先自制或可商用素材。

## 6. 5 天试做清单

1. 1 页脚本 + 镜头表，逐行标“实拍/录屏/AI/图”。
2. **先做 60 秒 LUT 对比样片**：同帧、同曝光、Resolve 分屏；不能说服自己就重做。
3. 录屏规范化：1080p60/4K30、隐藏通知、字号 125%、统一深浅色、鼠标减速。
4. 录 2–3 段口播，剪映清口播，确认 5–10 分钟时长。
5. HyperFrames 限时 2 小时做片头/章节卡/原理图；超时改用 Canva。
6. 字幕 + 专有名词表（Action5、QCS8550、EDL、abl_a 等）。
7. 封面 3 版 A/B：真实截图 + 大字标题，手机缩略图可读。
8. 合规检查：AI 标识、音乐/字体、商用档、肖像/声音授权。
9. Fact-check 表：型号/版本/价格/日期逐条对官网。
10. 发布：标题/简介/时间戳/置顶评论；按需勾选 AI 内容标识。

## 7. 关键来源

- HyperFrames：https://github.com/heygen-com/hyperframes · https://hyperframes.studio/pricing
- Sora 停运：https://help.openai.com/en/articles/20001152-what-to-know-about-the-sora-discontinuation
- Screen Studio：https://screen.studio/
- scrcpy：https://github.com/Genymobile/scrcpy
- 剪映：https://www.capcut.cn/
- 必剪：https://bcut.bilibili.cn/
- DaVinci Resolve：https://www.blackmagicdesign.com/products/davinciresolve/
- 可灵：https://klingai.com/
- 即梦：https://jimeng.jianying.com/
- 豆包语音：https://www.volcengine.com/product/doubao
- MiniMax：https://www.minimaxi.com/
- AI 标识办法：https://www.cac.gov.cn/2025-03/14/c_1743654684782215.htm
- B 站 AI 标识公告：https://www.bilibili.com/opus/1232263079773863942

## 8. 注意

- 该报告是选型建议，不是采购/法律意见；价格、区域可用性、商用条款下单前复核。
- 视频里所有产品功能、Root/EDL 风险、LUT 软件实现边界都要与当前 README 一致，不用 AI 画面替代真实操作。
