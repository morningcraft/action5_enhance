/* lut3d.c — 平台无关 3D LUT 运行时核心实现。
 * 见 lut3d.h 顶部的约定说明。
 */
#include "lut3d.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <math.h>

/* ---------- .cube 解析 ---------- */

static int parse_cube_line(char *line, float *r, float *g, float *b)
{
    char *p = line;
    /* 跳过前导空白 */
    while (*p == ' ' || *p == '\t') p++;
    if (*p == '\0' || *p == '#') return 0;    /* 空行/注释 */
    if (sscanf(p, "%f %f %f", r, g, b) == 3) return 1;
    return 0;
}

int lut3d_cube_file(const char *path, Lut3dCube *out, char *errmsg, size_t errlen)
{
    FILE *fp;
    char line[512];
    int n = 0, got_size = 0;
    float *vals = NULL;
    int cap = 0, cnt = 0;

    if (errmsg && errlen) errmsg[0] = '\0';

    fp = fopen(path, "r");
    if (!fp) {
        if (errmsg) snprintf(errmsg, errlen, "open %s failed", path);
        return -1;
    }

    while (fgets(line, sizeof(line), fp)) {
        char *lp = line;
        while (*lp == ' ' || *lp == '\t') lp++;
        if (*lp == '\0' || *lp == '#') continue;

        if (strncasecmp(lp, "LUT_3D_SIZE", 11) == 0) {
            if (sscanf(lp + 11, "%d", &n) == 1) { got_size = 1; }
            continue;
        }
        if (strncasecmp(lp, "DOMAIN", 6) == 0 || strncasecmp(lp, "TITLE", 5) == 0) continue;

        /* 数据行：三浮点 */
        float r, g, b;
        if (parse_cube_line(lp, &r, &g, &b)) {
            if (!got_size) { /* 未声明尺寸但出现数据——容错按后续重采样，先计数 */ }
            if (cnt >= cap) {
                int ncap = cap ? cap * 2 : 4096;
                float *nv = (float *)realloc(vals, (size_t)ncap * 3 * sizeof(float));
                if (!nv) { free(vals); fclose(fp); if (errmsg) snprintf(errmsg, errlen, "oom"); return -2; }
                vals = nv; cap = ncap;
            }
            vals[cnt*3+0] = r; vals[cnt*3+1] = g; vals[cnt*3+2] = b;
            cnt++;
        }
    }
    fclose(fp);

    if (!got_size || n <= 0) {
        free(vals); if (errmsg) snprintf(errmsg, errlen, "no LUT_3D_SIZE"); return -3;
    }

    /* 期望 cnt == n*n*n */
    size_t expect = (size_t)n * n * n;
    if ((size_t)cnt != expect) {
        free(vals); if (errmsg) snprintf(errmsg, errlen, "data rows %d != %d^3 (%zu)", cnt, n, expect); return -4;
    }

    out->size = n;
    out->vals = vals;
    return 0;
}

void lut3d_cube_free(Lut3dCube *c)
{
    if (!c) return;
    free(c->vals);
    c->vals = NULL;
    c->size = 0;
}

/* ---------- 三线性采样 .cube ---------- */
static float lerp(float a, float b, float t) { return a + (b - a) * t; }
static float clamp01(float x) { return x < 0.f ? 0.f : (x > 1.f ? 1.f : x); }

static void sample_plane(const Lut3dCube *c, float r, float g, float b, float *out)
{
    int N = c->size;
    int r0 = (int)floorf(r), g0 = (int)floorf(g), b0 = (int)floorf(b);
    int r1 = r0 + 1, g1 = g0 + 1, b1 = b0 + 1;
    if (r1 > N - 1) r1 = N - 1;
    if (g1 > N - 1) g1 = N - 1;
    if (b1 > N - 1) b1 = N - 1;
    float fr = r - r0, fg = g - g0, fb = b - b0;

    size_t S = (size_t)N * N;

    for (int ch = 0; ch < 3; ch++) {
        size_t i000 = (size_t)b0 * S + (size_t)g0 * N + (size_t)r0;
        size_t i100 = (size_t)b0 * S + (size_t)g0 * N + (size_t)r1;
        size_t i010 = (size_t)b0 * S + (size_t)g1 * N + (size_t)r0;
        size_t i110 = (size_t)b0 * S + (size_t)g1 * N + (size_t)r1;
        size_t i001 = (size_t)b1 * S + (size_t)g0 * N + (size_t)r0;
        size_t i101 = (size_t)b1 * S + (size_t)g0 * N + (size_t)r1;
        size_t i011 = (size_t)b1 * S + (size_t)g1 * N + (size_t)r0;
        size_t i111 = (size_t)b1 * S + (size_t)g1 * N + (size_t)r1;

        float v000 = c->vals[i000 * 3 + ch], v100 = c->vals[i100 * 3 + ch];
        float v010 = c->vals[i010 * 3 + ch], v110 = c->vals[i110 * 3 + ch];
        float v001 = c->vals[i001 * 3 + ch], v101 = c->vals[i101 * 3 + ch];
        float v011 = c->vals[i011 * 3 + ch], v111 = c->vals[i111 * 3 + ch];

        float x00 = lerp(v000, v100, fr);
        float x10 = lerp(v010, v110, fr);
        float x01 = lerp(v001, v101, fr);
        float x11 = lerp(v011, v111, fr);
        float y0 = lerp(x00, x10, fg);
        float y1 = lerp(x01, x11, fg);
        out[ch] = lerp(y0, y1, fb);
    }
}

static float scale01(float x, int n) { 
    x = clamp01(x);
    return x * (float)(n - 1);
}

void lut3d_sample(const Lut3dCube *c, float r, float g, float b, float *out)
{
    sample_plane(c, scale01(r, c->size), scale01(g, c->size), scale01(b, c->size), out);
}

/* ---------- 重采样到 ton³ ---------- */
float *lut3d_resample(const Lut3dCube *src, int ton)
{
    float *flat = (float *)malloc((size_t)ton * ton * ton * 3 * sizeof(float));
    if (!flat) return NULL;
    for (int b = 0; b < ton; b++) {
        for (int g = 0; g < ton; g++) {
            for (int r = 0; r < ton; r++) {
                float rr = (float)r / (float)(ton - 1);
                float gg = (float)g / (float)(ton - 1);
                float bb = (float)b / (float)(ton - 1);
                float v[3];
                lut3d_sample(src, rr, gg, bb, v);
                size_t i = (size_t)b * ton * ton + (size_t)g * ton + (size_t)r;
                flat[i*3+0] = v[0];
                flat[i*3+1] = v[1];
                flat[i*3+2] = v[2];
            }
        }
    }
    return flat;
}

/* ---------- RGBA8 3D 纹理 ---------- */
int lut3d_tex_rgba8(const float *flat, int ton, uint8_t *out)
{
    size_t total = (size_t)ton * ton * ton;
    for (size_t i = 0; i < total; i++) {
        float r = clamp01(flat[i*3+0]);
        float g = clamp01(flat[i*3+1]);
        float b = clamp01(flat[i*3+2]);
        out[i*4+0] = (uint8_t)(int)(r * 255.0f + 0.5f);
        out[i*4+1] = (uint8_t)(int)(g * 255.0f + 0.5f);
        out[i*4+2] = (uint8_t)(int)(b * 255.0f + 0.5f);
        out[i*4+3] = 255;
    }
    return 0;
}

/* ---------- CPU 应用（一像素） ---------- */
void lut3d_apply(float *out, const float *rgb, const float *flat, int ton, float strength)
{
    /* 用 flat（ton³）做查表：flat 已是 Resample 后的三线性 LUT，直接按 b慢 r快 索引 */
    float r = clamp01(rgb[0]) * (float)(ton - 1);
    float g = clamp01(rgb[1]) * (float)(ton - 1);
    float b = clamp01(rgb[2]) * (float)(ton - 1);
    int r0 = (int)floorf(r), g0 = (int)floorf(g), b0 = (int)floorf(b);
    int r1 = r0 + 1, g1 = g0 + 1, b1 = b0 + 1;
    if (r1 > ton - 1) r1 = ton - 1;
    if (g1 > ton - 1) g1 = ton - 1;
    if (b1 > ton - 1) b1 = ton - 1;
    float fr = r - r0, fg = g - g0, fb = b - b0;

    size_t S = (size_t)ton * ton;
    size_t i000 = (size_t)b0 * S + (size_t)g0 * ton + (size_t)r0;
    size_t i100 = (size_t)b0 * S + (size_t)g0 * ton + (size_t)r1;
    size_t i010 = (size_t)b0 * S + (size_t)g1 * ton + (size_t)r0;
    size_t i110 = (size_t)b0 * S + (size_t)g1 * ton + (size_t)r1;
    size_t i001 = (size_t)b1 * S + (size_t)g0 * ton + (size_t)r0;
    size_t i101 = (size_t)b1 * S + (size_t)g0 * ton + (size_t)r1;
    size_t i011 = (size_t)b1 * S + (size_t)g1 * ton + (size_t)r0;
    size_t i111 = (size_t)b1 * S + (size_t)g1 * ton + (size_t)r1;

    for (int ch = 0; ch < 3; ch++) {
        float v000 = flat[i000*3+ch], v100 = flat[i100*3+ch];
        float v010 = flat[i010*3+ch], v110 = flat[i110*3+ch];
        float v001 = flat[i001*3+ch], v101 = flat[i101*3+ch];
        float v011 = flat[i011*3+ch], v111 = flat[i111*3+ch];
        float x00 = lerp(v000, v100, fr);
        float x10 = lerp(v010, v110, fr);
        float x01 = lerp(v001, v101, fr);
        float x11 = lerp(v011, v111, fr);
        float y0 = lerp(x00, x10, fg);
        float y1 = lerp(x01, x11, fg);
        float lut = lerp(y0, y1, fb);
        out[ch] = clamp01(rgb[ch] + strength * (lut - rgb[ch]));
    }
}

/* ---------- 自检 ---------- */
int lut3d_selftest(void)
{
    /* 构造一个最小 .cube（2³ 恒等/LUT 可分辨），验证立方体积。 */
    Lut3dCube c;
    c.size = 2;
    c.vals = (float *)malloc(2*2*2*3*sizeof(float));
    /* 写入一个偏移 LUT：out = (r*0.5, g, b)，简单可判读 */
    /* 顶点顺序：b 慢 → g → r 快 */
    float V[8][3] = {
        {0.0f,0.0f,0.0f}, /* 000 */
        {0.5f,0.0f,0.0f}, /* 100 */
        {0.0f,0.5f,0.0f}, /* 010 */
        {0.5f,0.5f,0.0f}, /* 110 */
        {0.0f,0.0f,1.0f}, /* 001 */
        {0.5f,0.0f,1.0f}, /* 101 */
        {0.0f,0.5f,1.0f}, /* 011 */
        {0.5f,0.5f,1.0f}, /* 111 */
    };
    for (int i = 0; i < 8; i++) {
        c.vals[i*3+0]=V[i][0]; c.vals[i*3+1]=V[i][1]; c.vals[i*3+2]=V[i][2];
    }

    float inp[3] = {1.0f, 0.0f, 1.0f};   /* expect lut ~ (0.5, 0,1) at r=1 endpoint */
    float flat[2*2*2*3];
    for (int i = 0; i < 8; i++) for (int j=0;j<3;j++) flat[i*3+j]=c.vals[i*3+j];
    float out[3];
    lut3d_apply(out, inp, flat, 2, 1.0f);
    printf("[selftest] in=(1,0,1) applied -> %.3f %.3f %.3f (expect ~0.5 0 1)\n",
           out[0], out[1], out[2]);
    free(c.vals);
    return 0;
}
