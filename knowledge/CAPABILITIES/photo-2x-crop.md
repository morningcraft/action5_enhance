# 2x 与新增画幅

在 JPEG 输出路径上做中央逐像素裁切；DNG 仍保持全幅。这是无空间上采样的中央数字裁切，不是光学变焦或新增sensor模式；“无损”指几何不插值，不承诺JPEG量化无损。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**证据等级**　源码/离线：几何、ROI和特性门；同机：E02功能及E09最终1x2x复核，单profile限制。

## 1. 几何

原图 7296×5472（L 4:3）：

| 模式 | 输出 | 窗口 |
| --- | --- | --- |
| 1x 全幅 | 7296×5472 | 0,0,7296,5472 |
| 2x | 3648×2736 | 1824,1368,3648,2736 |
| 1:1 | 5472×5472 | 912,0,5472,5472 |
| 2.39:1 | 7296×3052 | 0,1210,7296,3052 |

- 2x 是中央裁切，不插值；细节来自全幅原图。
- 1:1/2.39:1 只改 JPEG 输出和取景窗口；DNG 全幅。
- 新增画幅只允许从原厂 L(4:3) 单拍选择；其他规格/模式组合各自验收，不外推。

## 2. 前置与回退

- 2x使用A5_FEATURE_ZOOM和已验L(4:3)单拍eligible门，不要求把CROP当作2x的开关；
- 1:1/2.39:1要求A5_FEATURE_CROP、photo-crop.supported为2及metadata-enabled，固定1x；
- 当前拍照条件（单拍/格式/尺寸）匹配；不匹配时回退原厂全幅。
- 当前B路径在lv_hook选取自有ROI/画幅窗口；旧2x viewport适配在preview_hook，已是640×480 ROI时跳过二次裁切。不改sensor mode/流配置。

## 3. 证据

- 同机：完整画幅/RAW功能范围见E02；E09仅再次实拍1x/2x并核对双屏zoom，不能写成M6复验了全部画幅。2x的24mm等效EXIF是约定标签，不是实测视角标定。
- 未验：其他画幅/分辨率/连拍/RAW 单独裁切。
- 历史判据强调“不能只凭返回码或输出尺寸证明 2x”，必须结合中央 ROI 代码与实际出片。

源码：[photo_geometry.h](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h) · [roi_copy.c](../../capabilities/photo-enhance/standalone_2x/roi_copy.c) · [preview_hook.c](../../capabilities/photo-enhance/standalone_2x/preview_hook.c)

## 4. 判据层级

输出像素数正确并不足以排除插值，须结合ROI复制代码和同帧/几何回执。反过来，两次独立快门会有曝光/时序差异，不能把跨帧JPEG逐像素不相等直接判作裁切错误。

主图、缩略图和回看图各有对应尺寸，header中的三个JPEG不是全写成主图大小；DNG预览宽高修正也不等于RAW本体跟随裁切。
