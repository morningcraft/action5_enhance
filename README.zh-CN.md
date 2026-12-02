**简体中文** | [English](README.md)

![Action 5 Workbench icon](branding/action5-workbench-icon-192.png)

# Action 5 Workbench

**给 DJI Osmo Action 5 Pro 加能力的工作台。**

不用 Linux 命令，不用自己编译固件。把相机用深刷线接到 Android 手机或 Mac，
点几下完成解锁和 Root；再用“能力包”给拍照模式加上 LUT、2x 裁切、JPEG+RAW 等功能。
想自己做功能，也可以用 AI 辅助写一个能力包。

> 非官方项目，与 DJI 没有隶属或授权关系。解锁和安装能力包都有风险，请先看[安全说明](SECURITY.md)。

## 一句话看懂

Action 5 原厂**没有机内实时 LUT**：只能在拍完后用 Mimo App 在导出时套 LUT。

这个项目给**拍照模式**增加 LUT 的机内预览、切换与直出：

1. 在手机上完成一次解锁和 Root；
2. 装一个叫 `photo-enhance` 的能力包；
3. 把 `.cube` 放进 `A5Enhance/LUT/`，重启相机；
4. 在拍照模式里选 LUT，预览、切换，直接拍出带 LUT 的照片。

> **能力包是什么？** 可以理解成相机上的一个小功能包。装上它，相机就多一个功能；不想要可以卸载或回退。

## 现在能做什么

### 1. 在手机上完成解锁和 Root

Android App 通过 USB Host 直接连接 9008 深刷模式：

- 自动读取相机自己的 stock ABL，在手机里完成派生和写入；
- 不需要用户准备 ABL 文件，也不需要电脑；
- 写入后回读校验，失败自动回滚；
- 保留 stock 备份，可恢复。

实测在 Action 5 Pro 实验机上，连接 9008 后写入约几秒完成；之后换普通 USB 3 数据线即可验证 Root。

### 2. 给拍照模式增加 LUT 和照片能力

安装 `photo-enhance` 能力包后，相机端可以使用：

- **拍照 LUT**：给拍照模式增加机内预览、切换与直出；导入 `.cube` 后可调浓度；
- **2x 变焦**：通过 CMOS 中心裁切实现等效 2X 无损变焦的 24mm 焦段，不是光学变焦；
- **新增画幅**：拍照增加 1:1、2.39:1；
- **JPEG+RAW**：保留 JPEG 的同时保存完整传感器尺寸的 DNG；
- 其他：LUT 目录管理、照片元数据、失败回退。

> 拍照 LUT 当前由**软件算法**实现，尚未跑通 QNN/DSP/GPU 硬件加速，后续更新可能提供。
> 视频 LUT 目前还在研究阶段，不是稳定功能。

### 怎么导入 CUBE

1. 用 MTP 或读卡器连接相机。
2. 在**内建存储根目录**或 **SD 卡根目录**下找到 `A5Enhance/LUT/`；首次安装后会创建。
3. 把 `.cube` 文件复制进去。
4. **重启相机**。`photo-enhance` 启动时会自动扫描，不需要先打开相机 LUT 菜单。
5. 扫描完成后，在拍照模式的 LUT 菜单选择；可在预览中切换、调浓度，直接拍出带 LUT 的照片。

仓库不附带 `.cube` 或 LUT 资源，请使用你自己的文件。

### 3. 一套能力包和 CLI

项目把功能拆成可安装的能力包：

| 能力包 | 作用 |
|---|---|
| `Foundation` | 相机侧运行框架、安装/回退/恢复 |
| `a5CLI` | 命令行/Agent 接口，让用户或自己的 Agent 直接控制相机做各种操作，不只是诊断 |
| `photo-enhance` | 拍照 LUT、2x、1:1/2.39:1 画幅、JPEG+RAW 等照片能力 |
| `devtools-ui` | 工程界面和调试入口 |

Workbench 支持安装、卸载、回退和恢复；能力包出问题可以回到上一个版本。

### 4. 自己用 AI 做能力包

仓库里有能力包示例和 SDK 说明。你可以用 AI 辅助写 Python/C 小功能，
按项目格式打包成能力包，再通过 Workbench 安装到相机。

当前自定义包仍需要走项目的包格式和校验流程；面向普通用户的“一键导入自制包”
还在完善中。开发者入口见 [BUILDING.md](BUILDING.md) 和 `examples/`。

## 适合谁

- 想让 Action 5 拍照时用上自己 LUT 的摄影爱好者；
- 想通过中心裁切获得 2x 构图、或使用 1:1/2.39:1 画幅的创作者；
- 想把相机变成可折腾平台的技术玩家；
- 想用 AI 写小功能、自己装到相机上的开发者。

不需要会写代码，但要能看懂“插深刷线、进 9008、点安装”这些步骤；
解锁和写分区有风险，不适合完全不想折腾的人。

## 怎么开始

1. 下载 Android APK 或 macOS DMG（见下方 Release）。
2. 用深刷线让相机进入 9008，按页面提示完成解锁和 Root。
3. 换普通 USB 3 数据线，安装 `photo-enhance` 能力包。
4. 把 `.cube` 放进 `A5Enhance/LUT/`，重启相机；之后在拍照模式选择 LUT。

详细步骤见 [BUILDING.md](BUILDING.md) 和 [SUPPORT.md](SUPPORT.md)。

## 当前边界

- 仅支持 Action 5 Pro，profile `qcs8550_ac204`，固件基线 `ac204-b4deabe-5.15.123-ab602`；
- macOS 仅 Apple Silicon，macOS 13+；
- Android 8.0+，需要 USB Host/OTG；
- 拍照 LUT 为软件实现，尚未硬件加速；视频 LUT、更多机型和固件仍在研究；
- 能力包以 root 权限运行，只安装你信任的包。

## 下载与源码

- Release：https://github.com/morningcraft/action5_enhance/releases
- 当前版本：**0.4.0**（2026-12-01）
- 源码：https://github.com/morningcraft/action5_enhance
- 许可证：代码 GPL-3.0-or-later；文档 CC BY-SA 4.0

## 仓库结构

```text
workbench/      Workbench UI、macOS/Android 宿主
foundation/     相机侧运行时、EDL 准备与恢复
capabilities/   能力包源码
knowledge/      架构、安全、管线参考
examples/       能力包示例
tests/          测试
```

安全说明见 [SECURITY.md](SECURITY.md)，架构见 [ARCHITECTURE.md](ARCHITECTURE.md)。
