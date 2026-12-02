/* lut3d.h — 平台无关的 3D LUT（.cube）运行时核心（G1 方案 Y 的可复用内核）。
 *
 * 目的：把 .cube 文件解析、重采样到目标尺寸、生成 RGBA8 3D 纹理数据、以及
 *       CPU 三线性查表+浓度混合，全部做成可 C / arm64 交叉编译的纯函数库。
 *       —— 这些逻辑与设备端 GLSL fragment shader 完全一致（平台无关层），
 *          主机/设备共用同一份代码，保证「预览=录制」同一 LUT。
 *
 * 约定（与 action5/tools/build_lut_preview_data.py 完全一致，已实证）：
 *   - .cube 行序：b 最慢、g 中、r 最快；flat 索引 i = b*N*N + g*N + r。
 *   - 输出 3D 纹理：RGBA8，每点 4 字节 (R,G,B,A=255)，按 `D3D 尺寸 × 尺寸 × 尺寸`。
 *   - 采样坐标：把 0..1 的 (r,g,b) 映射到 [0, size-1]，做三线性插值。
 *
 * 这两个 API 是可测试的正确性基准（C 结果 vs Python 管线字节级比对）。
 */
#ifndef LUT3D_H
#define LUT3D_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ---- .cube 解析 ---- */
typedef struct Lut3dCube {
    int size;              /* N（单维格点数） */
    float *vals;           /* N*N*N*3，flat 序 i = b*N*N + g*N + r */
} Lut3dCube;

/* 从文件读 .cube。成功返回 0，失败返回负值（errmsg 写原因）。 */
int lut3d_cube_file(const char *path, Lut3dCube *out, char *errmsg, size_t errlen);

/* 释放 cube。 */
void lut3d_cube_free(Lut3dCube *c);

/* ---- 三线性采样（任一 .cube），rgb 为 0..1，out 为 0..1 ---- */
void lut3d_sample(const Lut3dCube *c, float r, float g, float b, float *out);

/* ---- 三线性重采样（.cube N³ -> 目标 ton³），返回 flat (b慢 r快)，调用方 free。 ---- */
float *lut3d_resample(const Lut3dCube *src, int ton);

/* ---- 生成 RGBA8 3D 纹理数据 ---- */
/* flat = lut3d_resample 的结果（ton³*3）；out 写成 ton³*4 字节（RGBA8，A=255）。
 * 返回 0 成功。调用方负责分配 out 缓冲（ton*ton*ton*4）。 */
int lut3d_tex_rgba8(const float *flat, int ton, uint8_t *out);

/* ---- CPU 三线性查表（一像素），用于正确性或非 GPU 路径 ---- */
/* rgb 输入 0..1，out 0..1；flat 为 ton³*3；strength 0..1（=G1 浓度）。 */
void lut3d_apply(float *out, const float *rgb, const float *flat, int ton, float strength);

/* ---- C 侧字节级正确性校验样例（命令行工具用） ---- */
int lut3d_selftest(void);

#ifdef __cplusplus
}
#endif

#endif /* LUT3D_H */
