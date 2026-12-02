**简体中文** | [English](README.md)

<div align="center">

<img src="branding/png/action5-workbench-icon-256.png" width="128" alt="Action 5 Workbench">

<h1>Action 5 Workbench</h1>

<p><b>把 Action 5 Pro 变成一台可以装 LUT、也能自己加功能的相机。</b></p>
<p>手机解锁 Root · 拍照 LUT · 2x · 自定义能力包</p>

[![Release](https://img.shields.io/github/v/release/morningcraft/action5_enhance?label=release)](https://github.com/morningcraft/action5_enhance/releases/latest)
![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-13%2B%20Apple%20Silicon-000000?logo=apple&logoColor=white)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

</div>

> [!WARNING]
> 这是非官方项目，与 DJI 没有隶属或授权关系。解锁、写分区和安装能力包都有风险；请先阅读[安全说明](SECURITY.md)。

## 它解决什么问题

Action 5 原厂**没有机内实时 LUT**：只能在拍摄后把素材导入 Mimo App，在导出时套 LUT。

Workbench 把这套流程搬进相机：

1. 用深刷线在 **Android 手机**或 Mac 上完成一次解锁和 Root；
2. 安装 `photo-enhance` 能力包；
3. 把 `.cube` 放进相机的 `A5Enhance/LUT/`，重启相机；
4. 在**拍照模式**里选择 LUT，机内预览、切换、调浓度，直接拍出带 LUT 的照片。

> **能力包是什么？** 相机上的一个小功能包。装上就多一个功能；不想要可以卸载或回退。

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

## 你能得到什么

| 能力 | 具体体验 |
|---|---|
| **手机解锁 Root** | Android App 通过 USB Host 连接 9008，自动读取 stock ABL、在手机里派生并写入；不用电脑、不用自备 ABL，失败自动回滚 |
| **拍照 LUT** | 给拍照模式增加机内预览、切换与直出；导入 `.cube`，支持强度调节 |
| **2x 变焦** | CMOS 中心裁切，等效 2X 无损变焦的 24mm 焦段，不是光学变焦 |
| **新画幅** | 拍照增加 1:1、2.39:1 |
| **JPEG+RAW** | 保留 JPEG，同时保存完整传感器尺寸的 DNG |
| **能力包 / CLI** | Foundation、a5CLI、photo-enhance、devtools-ui；a5CLI 让用户或自己的 Agent 直接控制相机 |
| **自己做功能** | 仓库有示例和 SDK 路径，可以用 AI 辅助写能力包 |

## 拍照 LUT 怎么用

### 1. 安装能力包

在 Workbench 里安装 `photo-enhance`。它依赖 `Foundation`，Workbench 会自动带上依赖。

### 2. 导入 CUBE

1. 用 MTP 或读卡器连接相机。
2. 在内建存储根目录或 SD 卡根目录找到：

   ```text
   A5Enhance/LUT/
   ```

   首次安装后目录会自动创建。

3. 把 `.cube` 复制进去。
4. **重启相机**。`photo-enhance` 启动时会自动扫描，不需要先打开相机 LUT 菜单。
5. 扫描完成后，在拍照模式打开 LUT 菜单，选择、预览、调浓度，直接拍摄。

> 仓库不附带 `.cube` 或 LUT 资源，请使用你自己的文件。

### 3. 当前实现边界

- 拍照 LUT 目前是**软件算法**实现，尚未跑通 QNN/DSP/GPU 硬件加速，后续更新可能提供；
- 视频 LUT 仍在研究阶段，不是稳定功能；
- 2x 是中心裁切，不是光学变焦；
- 不同固件的目录路径可能变化，当前只支持下面写明的基线。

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

## 能力包和 Agent

| 能力包 | 作用 |
|---|---|
| `Foundation` | 相机侧运行框架、安装/回退/恢复 |
| `a5CLI` | 命令行/Agent 接口，让用户或自己的 Agent 直接控制相机做各种操作，不只是诊断 |
| `photo-enhance` | 拍照 LUT、2x、1:1/2.39:1、JPEG+RAW |
| `devtools-ui` | 工程界面和调试入口 |

开发者可以从 [`examples/`](examples/) 和 [BUILDING.md](BUILDING.md) 开始；当前自定义包仍需走项目的包格式和校验流程。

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
