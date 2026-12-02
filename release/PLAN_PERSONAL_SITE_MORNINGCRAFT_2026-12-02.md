# morningcraft.cc 个人主页规划

日期：2026-12-02  
状态：规划；不开始建站

## 定位

`morningcraft.cc` 不是单一项目落地页，而是 Raven 的个人主页与项目入口：

- 个人介绍 / 当前在做什么；
- 项目列表与状态；
- 每个项目的文档、更新、下载、能力包；
- 文章/笔记/复盘；
- 统一的发布与在线能力入口。

Action 5 Workbench 只是第一个项目，不是站点本身。

## 信息架构

```text
/
├── 首页（人 + 当前项目 + 最近更新）
├── projects/
│   ├── action5-workbench/
│   ├── <future-project>/
├── notes/            文章/复盘
├── releases/         版本与下载
└── about/            联系方式/边界
```

能力包目录建议独立子域：

```text
packages.morningcraft.cc   签名 catalog + 包
download.morningcraft.cc   大文件/R2 直链
```

## 技术建议

- 内容型主页优先静态站：Astro 或纯静态 HTML + Markdown；
- Cloudflare Pages 托管；
- R2 存下载与能力包；
- GitHub 作为源码/Release 源；
- 不在第一版引入数据库、登录、复杂 CMS；
- 每个项目一份 `project.json`（名称、状态、简介、链接、下载、能力包 id），构建时生成页面；
- 个人主页与包目录共享域名/品牌，但独立部署、独立回滚。

## 多 Agent 拆分

先定合同，再并行，避免多个 Agent 改同一文件。

| 工作流 | 负责 | 产物 |
|---|---|---|
| 站点架构/内容 | 信息架构、项目 registry、文案 | `site/` 结构、`project.json` schema、首页/项目页内容 |
| 视觉/前端 | 设计系统、响应式、可访问性 | 组件、页面、构建配置 |
| 发布/能力目录 | catalog 生成、R2 上传、签名 | 发布脚本、catalog 合同 |
| Action5 接入 | Android/macOS 解析器 | 两端包源逻辑 |
| 验收/文档 | 测试矩阵、SEO、性能、发布检查 | 验收报告、部署说明 |

执行方式：

1. 主 Agent 定 `project.json` / catalog / URL 合同；
2. 各 Agent 在独立 worktree 做自己的模块；
3. 主 Agent 只做集成、审查、合并；
4. 每轮只允许一个 Agent 改共享文件（导航、设计 token、catalog schema）；
5. 用 `workflow` 做批量页面/项目检查，不用多个 Agent 同时改同一分支。

## 第一版范围

- 首页；
- 项目列表 + Action5 项目页；
- 项目页链接到 GitHub/Release/能力包目录；
- 一页 About；
- 基础 SEO、OG、响应式；
- 不做登录、评论、后台、统计大屏。

## 与 0.5 的关系

- 0.5 先做能力包目录（功能优先）；
- 个人主页可以复用同一套项目元数据和发布信息；
- 不建议把“个人主页改版”和“0.5 包上云”塞进同一个发布分支；
- 两者共享域名和品牌，但代码/部署/回滚独立。

## 下一步

1. 确认站点技术栈与第一版页面范围；
2. 定 `project.json` 和 catalog 合同；
3. 再拆 Agent 并行做页面、发布、接入；
4. 先做静态可部署版本，不先做复杂后台。
