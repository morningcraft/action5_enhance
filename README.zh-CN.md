**简体中文** | [English](README.md)

<div align="center">

<img src="branding/png/action5-workbench-icon-256.png" width="128" alt="Action 5 Enhance">

<h1>Action 5 Enhance</h1>

<p><b>挖掘并扩展 DJI Osmo Action 5 Pro 的能力。</b></p>
<p>Workbench · photo-enhance · a5CLI · 架构笔记</p>

[![Release](https://img.shields.io/github/v/release/morningcraft/action5_enhance?label=release)](https://github.com/morningcraft/action5_enhance/releases/latest)
![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-13%2B%20Apple%20Silicon-000000?logo=apple&logoColor=white)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

</div>

> [!WARNING]
> 非官方项目，与 DJI 没有隶属或授权关系。解锁、写分区和安装能力包都有风险；请先阅读[安全说明](SECURITY.md)。

> [!TIP]
> 第一次用 Workbench？看 **[完整图文教程：从深刷线到扩展包](https://download.morningcraft.cc/action_enhance/workbench/tutorial/)** —— 有实际界面截图、macOS / Android 两条路线，以及每一步的下一步提示。

## 这个仓库是什么

`action5_enhance` **不是一个单独的 App**，而是围绕 Action 5 Pro 的能力挖掘与扩展全集。

这里同时维护三类东西：

- 已经验证、可以安装和回退的**能力组件**；
- 一个负责刷机、解锁、安装和恢复的**工作台**；
- 不断补充的**相机架构、能力边界和踩坑记录**。

### 已经释放的能力

| 组件 | 类型 | 你得到什么 |
|---|---|---|
| **Workbench** | 桌面 + Android 工作台 | 手机或 Mac 刷机/解锁、安装能力包、回退与恢复 |
| **Foundation** | 相机侧运行框架 | 能力包的安装、依赖、回退和恢复底座 |
| **photo-enhance** | 相机能力包 | 拍照 LUT、2x、1:1/2.39:1 画幅、JPEG+RAW |
| **a5CLI** | 相机 CLI / Agent 接口 | 让你或自己的 Agent 直接控制相机做各种操作，不只是诊断 |
| **devtools-ui** | 相机能力包 | 工程界面和调试入口 |

`knowledge/` 里持续记录相机架构、管线、安全边界和踩坑；这些内容不是“已发布功能”，但会随着项目推进不断更新。

当前版本：**0.5.2.1**（2026-12-20，macOS 热修；Android 0.5.2）。

## 核心能力

### Workbench：刷机、解锁、装能力的工作台

Workbench 把原本要在终端里做的步骤收进一个界面：

- Android 手机通过 USB Host 连接 9008，自动读取 stock ABL、在手机里派生并写入；
- macOS 端提供同样的安装、回退、恢复入口；
- 不需要用户准备 ABL 文件，失败会回滚；
- 换普通 USB 3 数据线后即可安装能力包、查看相机状态。

### photo-enhance：把拍照能力往前推

Action 5 原厂**没有机内实时 LUT**：只能在拍摄后把素材导入 Mimo App，在导出时套 LUT。

`photo-enhance` 扩展的是**拍照模式**：

- **LUT 机内预览、切换与直出**：导入 `.cube`，在拍照模式里选 look、调浓度，直接拍出带 LUT 的照片；
- **2x 变焦**：通过 CMOS 中心裁切实现等效 2X 无损变焦的 24mm 焦段，不是光学变焦；
- **新画幅**：拍照增加 1:1、2.39:1；
- **JPEG+RAW**：保留 JPEG，同时保存完整传感器尺寸的 DNG；
- LUT 目录管理、照片元数据、失败回退。

> 拍照 LUT 当前由**软件算法**实现，尚未跑通 QNN/DSP/GPU 硬件加速，后续更新可能提供。视频 LUT 仍在研究阶段。

### a5CLI：给 VibeCoding 和 Agent 的 CLI

`a5CLI` 不只是一组诊断命令，它让用户或自己的 Agent 能直接操作相机：

- 读状态、切模式、调参数、触发操作；
- 作为 VibeCoding 的落点：用 AI 写脚本/能力，通过 CLI 或能力包装回相机；
- 和 Workbench、Foundation 共用同一套安装/回退边界。

### Foundation / devtools-ui

`Foundation` 负责能力包在相机侧的运行、依赖和恢复；`devtools-ui` 提供工程界面和调试入口。它们通常不需要单独操作，但决定了能力包能否稳定安装和回退。

## 界面

<table>
  <tr>
    <td width="64%" valign="top">
      <img src="docs/images/workbench-desktop.png" alt="Workbench 桌面端界面">
      <br><sub><b>Workbench</b>：能力包安装、回退与恢复</sub>
    </td>
    <td width="36%" valign="top">
      <img src="docs/images/workbench-mobile.png" alt="手机端界面">
      <br><sub><b>手机端</b>：同一套响应式界面，单手操作</sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/images/camera-lut-menu.png" alt="相机内 LUT 菜单" width="72%">
      <br><sub><b>相机内 LUT 菜单</b>：切换 look、调节强度、确认应用</sub>
    </td>
  </tr>
</table>

<sub>桌面/手机截图为本地演示模式；相机菜单为真机截图。</sub>

## 拍照 LUT 怎么用

### 1. 安装能力包

在 Workbench 里安装 `photo-enhance`。它依赖 `Foundation`，Workbench 会自动带上依赖。

### 2. 导入 CUBE

1. 用 MTP 或读卡器连接相机。
2. 在内建存储根目录或 SD 卡根目录找到 `A5Enhance/LUT/`；首次安装后自动创建。
3. 把 `.cube` 复制进去。
4. **重启相机**。`photo-enhance` 启动时会自动扫描，不需要先打开相机 LUT 菜单。
5. 扫描完成后，在拍照模式打开 LUT 菜单，选择、预览、调浓度，直接拍摄。

> 仓库不附带 `.cube` 或 LUT 资源，请使用你自己的文件。

### 推荐免费 LUT 来源

- [松影俱乐部（松下影像）实时 LUT 库](https://www.panasonicshuma.cn/RealtimeLUTLibrary/list.aspx?lcid=113)
- [大疆官方 Action 5 Pro Rec.709 to Color Grading LUTs（梅、兰、竹、菊四款打包 ZIP）](https://terra-1-g.djicdn.com/851d20f7b9f64838a34cd02351370894/AC204%E8%BD%AF%E4%BB%B6/%E5%A4%A7%E5%B8%88%E6%BB%A4%E9%95%9C/DJI%20OSMO%20Action%205%20Pro%20Rec.709%20to%20Color%20Grading%20LUTs.zip)

**请使用基于标准 Rec.709 / 松下 STD（标准）色彩风格制作的 LUT；上面大疆官方套装即为 Rec.709 → Color Grading，适配当前路径。** 不要选为 V-Log、HLG 等输入风格制作的 LUT；当前拍照 LUT 走标准 RGB/709 输入，输入风格不匹配会导致颜色不对。下载 `.cube` 后，按上面的路径复制到 `A5Enhance/LUT/` 即可。

## 三步开始

| 步骤 | 做什么 |
|---|---|
| **1. 解锁** | 用深刷线让相机进入 9008；Android App 或 Mac 按页面提示完成解锁和 Root |
| **2. 安装** | 换普通 USB 3 数据线，安装 `photo-enhance` |
| **3. 用起来** | 把 `.cube` 放进 `A5Enhance/LUT/`，重启；在拍照模式选 LUT |

## 下载

**[前往最新 Release](https://github.com/morningcraft/action5_enhance/releases/latest)**

- Android APK：Android 8.0+，需要 USB Host/OTG，不需要手机 root；
- macOS DMG：Apple Silicon，macOS 13+，内置 Node/Python/adb，无需自己装依赖。

> macOS App 目前是 ad-hoc 签名、未公证。首次打开若被拦截，请在「系统设置 → 隐私与安全性」允许，或右键 App → 打开。

## 支持范围

| 项 | 范围 |
|---|---|
| 相机 | Action 5 Pro，profile `qcs8550_ac204`，固件基线 `ac204-b4deabe-5.15.123-ab602` |
| Android | 8.0+，USB Host/OTG |
| macOS | 13+，Apple Silicon（M1/M2/M3/M4） |
| 视频 LUT | 尚未稳定支持 |
| 其他机型/固件 | 未验证 |

## 开发者

- 能力包示例：[`examples/`](examples/)
- 构建与测试：[BUILDING.md](BUILDING.md)
- 架构与边线：[`knowledge/`](knowledge/)
- 相机侧 SDK/运行时：[`foundation/`](foundation/)

当前自定义包仍需走项目的包格式和校验流程；面向普通用户的“一键导入自制包”还在完善中。

## 安全

- 能力包以 **root 权限**在相机上运行，只安装你信任的包；
- EDL/解锁/恢复过程中断电或误操作可能让相机无法启动，请先保留 stock 备份；
- 不要提交厂商固件、Firehose loader、ABL 镜像、用户数据或签名私钥。

更多见 [SECURITY.md](SECURITY.md) 和 [knowledge/SAFETY.md](knowledge/SAFETY.md)。

## 项目结构

```text
workbench/      Workbench UI、macOS/Android 宿主
foundation/     相机侧运行时、EDL 准备与恢复
capabilities/   能力包源码
knowledge/      架构、安全、管线参考
examples/       能力包示例
docs/           README 截图
```

## 许可证

代码采用 **GPL-3.0-or-later**；文档和图表采用 **CC BY-SA 4.0**。参见 `LICENSE`、`LICENSES/`、`NOTICE.md` 和 `THIRD_PARTY.md`。
