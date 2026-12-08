# 2x 与新增画幅

在 JPEG 输出路径上做中央逐像素裁切；0.4.14 起 L16:9 JPEG+RAW 2x 同时对 DNG CFA 做同窗口中央裁切，L4:3 与 1x DNG 仍保持全幅。这是无空间上采样的中央数字裁切，不是光学变焦或新增sensor模式；“无损”指几何不插值，不承诺JPEG量化无损。

当前 2x 覆盖 **L 4:3（7296×5472）** 与 **L 16:9（8000×4512）**；两者都是中央逐像素裁切，保留原厂 EXIF 方向标签。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**证据等级**　源码/离线：几何、ROI、特性门；同机：E02、E09 的 L4:3 复核，以及 2026-12-08 L16:9 横竖 1x/2x 实拍（预览 pump 日志 APPLY 640×360）。

## 1. 几何

原图 L 4:3 为 7296×5472；L 16:9 为 8000×4512：

| 模式 | 输出 | 窗口 |
| --- | --- | --- |
| L 4:3 1x 全幅 | 7296×5472 | 0,0,7296,5472 |
| L 4:3 2x | 3648×2736 | 1824,1368,3648,2736 |
| L 16:9 1x 全幅 | 8000×4512 | 0,0,8000,4512 |
| L 16:9 2x | 4000×2256 | 2000,1128,4000,2256 |
| L 4:3 1:1 | 5472×5472 | 912,0,5472,5472 |
| L 4:3 2.39:1 | 7296×3052 | 0,1210,7296,3052 |

- 2x 是中央裁切，不插值；细节来自全幅原图。
- 1:1/2.39:1 只改 JPEG 输出和取景窗口；DNG 全幅。
- L 16:9 的 2x + JPEG+RAW：JPG 与 DNG CFA 都裁到同一中央窗口（0.4.14 起）；L4:3 DNG 仍全幅。
- 新增画幅只允许从原厂 L(4:3) 单拍选择；其他规格/模式组合各自验收，不外推。
- L 16:9 2x 保留原厂 JPEG Orientation 标签（竖拍时仍为 6/8，存储宽高仍为横向像素）；这不是重新旋转像素，而是沿原厂元数据约定。

## 2. 前置与回退

- 2x 使用 A5_FEATURE_ZOOM 和 L(4:3)/L(16:9) eligible 门；两画幅都沿用原厂 L Burst 档，单 pending job 设计保持；16:9 已于 2026-12-08 复测四档 20/20；不要求把 CROP 当作 2x 的开关；
- 2x Burst+LUT 已通过四档（20/20，LUT 48–60ms/帧）；1x Burst 不套 LUT：1x LUT+编码约 500ms，长于最快原生帧间隔，实测会 JOB_COLLISION/RETURN_FALLBACK；1x 单拍 LUT 仍可用。
- 取景由 preview_hook 的 50ms source pump 主动下发中央 2x viewport，覆盖 4:3 与 16:9；不依赖下一帧 commit 才更新，1x/2x 按钮切换即时生效；
- 1:1/2.39:1 的源仍只允许 L(4:3)；入口菜单保留原有“从其他普通照片格式自动切到 L4:3 再应用”的行为，应用时固定 1x；
- 当前拍照条件（单拍/格式/尺寸）匹配；不匹配时回退原厂全幅。
- 当前B路径在lv_hook选取自有ROI/画幅窗口；旧2x viewport适配在preview_hook，已是640×480 ROI时跳过二次裁切。不改sensor mode/流配置。

## 3. 证据

- 同机：完整画幅/RAW功能范围见E02；E09仅再次实拍 L 4:3 的1x/2x并核对双屏zoom，不能写成M6复验了全部画幅。2x的24mm等效EXIF是约定标签，不是实测视角标定。
- L 16:9 2x：2026-12-08 同机实拍通过（横 4000×2256/Orientation 1、竖 4000×2256/Orientation 6；DigitalZoomRatio=2、35mm=24；LUT 元数据正常）；证据 action5/notes/evidence/2026-12-08_photo_l169_2x_device/RESULT.md。L 4:3 2x/1x 同机回归：3648×2736 与 7296×5472，Orientation 1，DigitalZoom=2/1，35mm=24/12；stock L16:9 2x（关 LUT）与 L16:9 2x+JPEG+RAW/DNG 也已实拍（DNG 全幅 8000×4512）。
- 0.4.14：JPEG+RAW 2x 已补上 DNG CFA 中央裁切（4:3/16:9 同窗口）；2026-12-09 真机 L16:9 2x+JPEG+RAW 回执 0888：DNG 4000×2256、ActiveArea 0 0 2256 4000、DigitalZoom=2、35mm=24，日志 DNG_CROP_2X result=0。1x DNG 仍全幅；L4:3 2x DNG 与 Burst+LUT 组合未在本轮重拍。
- 历史判据强调“不能只凭返回码或输出尺寸证明 2x”，必须结合中央 ROI 代码与实际出片。

源码：[photo_geometry.h](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h) · [roi_copy.c](../../capabilities/photo-enhance/standalone_2x/roi_copy.c) · [preview_hook.c](../../capabilities/photo-enhance/standalone_2x/preview_hook.c)

## 4. 判据层级

输出像素数正确并不足以排除插值，须结合ROI复制代码和同帧/几何回执。反过来，两次独立快门会有曝光/时序差异，不能把跨帧JPEG逐像素不相等直接判作裁切错误。

主图、缩略图和回看图各有对应尺寸，header中的三个JPEG不是全写成主图大小；0.4.14 的 DNG CFA 裁切只改 RAW 尺寸/裁剪标签和 CFA 数据，内嵌 JPEG 预览仍沿用原厂预览。
