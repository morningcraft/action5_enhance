#define _POSIX_C_SOURCE 200809L
#include "photo_lut.h"
#include "../lut3d_runtime/lut3d.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifdef A5_LUT_PROFILE
#include <time.h>
static double a5_prof_ms(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec*1000.0 + (double)ts.tv_nsec/1000000.0;
}
#define A5_PROF(...) fprintf(stderr, __VA_ARGS__)
#else
#define A5_PROF(...) ((void)0)
#endif

/* Darwin has no O_NOFOLLOW for open(2); Linux/device builds use the real flag. */
#ifndef O_NOFOLLOW
#define O_NOFOLLOW 0
#endif

enum { A5LT_HEADER = 40, MAX_N = 65 };
typedef struct { int size; float lo[3], hi[3], *v; } A5Lut;
typedef struct { float cb, cr; uint8_t y; } Color;
enum { UV_CODES = 65536, Y_CODES = 256, MAX_PALETTE_ROWS = 8192,
       MAX_PALETTE_COLORS = 262144, MIN_PALETTE_PIXELS = 65536 };
typedef struct {
    uint16_t *uv_rows;
    uint32_t *indices;
    Color *colors;
} Palette;
typedef struct {
    const uint8_t *in;
    uint8_t *out;
    unsigned w, h, y0, y1;
    const A5Lut *lut;
    float strength;
    int matrix, limited;
    const Palette *palette;
} Job;

static float clip(float x) { return x < 0.f ? 0.f : x > 1.f ? 1.f : x; }
static uint8_t q(float x) { x = floorf(x + .5f); return (uint8_t)(x < 0 ? 0 : x > 255 ? 255 : x); }
static uint32_t le32(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1]<<8 | (uint32_t)p[2]<<16 | (uint32_t)p[3]<<24; }
static float lef(const uint8_t *p) { uint32_t u=le32(p); float f; memcpy(&f,&u,4); return f; }

static int read_all(int fd, uint8_t *p, size_t n) { while(n) { ssize_t r=read(fd,p,n); if(r<0 && errno==EINTR) continue; if(r<=0) return -1; p+=r; n-=(size_t)r; } return 0; }
static int write_all(int fd, const uint8_t *p, size_t n) { while(n) { ssize_t r=write(fd,p,n); if(r<0 && errno==EINTR) continue; if(r<=0) return -1; p+=r; n-=(size_t)r; } return 0; }
static void free_lut(A5Lut *l) { free(l->v); memset(l,0,sizeof(*l)); }

static int load_lut(const char *name, A5Lut *l) {
    struct stat st; uint8_t h[A5LT_HEADER]; int fd = open(name, O_RDONLY|O_NOFOLLOW);
    if(fd<0 || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size < A5LT_HEADER) goto bad;
    if(read_all(fd,h,sizeof(h)) || memcmp(h,"A5LT",4) || le32(h+4)!=1 || le32(h+12)!=0) goto bad;
    l->size=(int)le32(h+8); if(l->size<2 || l->size>MAX_N) goto bad;
    for(int c=0;c<3;c++) { l->lo[c]=lef(h+16+c*4); l->hi[c]=lef(h+28+c*4); if(!isfinite(l->lo[c])||!isfinite(l->hi[c])||l->lo[c]>=l->hi[c]) goto bad; }
    size_t count=(size_t)l->size*l->size*l->size*3, bytes=count*sizeof(float);
    if(bytes > 65u*65u*65u*3u*sizeof(float) || st.st_size != (off_t)(A5LT_HEADER+bytes)) goto bad;
    l->v=malloc(bytes); if(!l->v || read_all(fd,(uint8_t*)l->v,bytes)) goto bad;
    for(size_t i=0;i<count;i++) if(!isfinite(l->v[i])) goto bad;
    close(fd); return 0;
bad: if(fd>=0) close(fd); free_lut(l); return -1;
}
static int identity(const A5Lut *l) {
    if(l->lo[0]!=0||l->lo[1]!=0||l->lo[2]!=0||l->hi[0]!=1||l->hi[1]!=1||l->hi[2]!=1) return 0;
    for(int b=0;b<l->size;b++) for(int g=0;g<l->size;g++) for(int r=0;r<l->size;r++) { size_t i=((size_t)b*l->size*l->size+(size_t)g*l->size+r)*3; if(l->v[i]!=(float)r/(l->size-1)||l->v[i+1]!=(float)g/(l->size-1)||l->v[i+2]!=(float)b/(l->size-1)) return 0; } return 1;
}
typedef struct { float kr, kb, kg, red_scale, blue_scale; } PhotoMatrix;

static PhotoMatrix matrix_for(int matrix) {
    float kr = matrix == 601 ? .299f : .2126f;
    float kb = matrix == 601 ? .114f : .0722f;
    return (PhotoMatrix){kr, kb, 1.f - kr - kb, 2.f * (1.f - kr), 2.f * (1.f - kb)};
}

static Color transform(const Job *job, const PhotoMatrix *matrix, uint8_t y,
                       float u, float v) {
    float yy = job->limited ? ((float)y - 16.f) / 219.f : y / 255.f;
    float rgb[3];
    /* Compute the entire matrix before clipping: clipping R/B first corrupts G
       for saturated YCbCr values outside the RGB gamut. */
    rgb[0] = yy + matrix->red_scale * v;
    rgb[2] = yy + matrix->blue_scale * u;
    rgb[1] = (yy - matrix->kr * rgb[0] - matrix->kb * rgb[2]) / matrix->kg;
    for (int channel = 0; channel < 3; ++channel) rgb[channel] = clip(rgb[channel]);

    float sample[3], mapped[3];
    for (int channel = 0; channel < 3; ++channel)
        sample[channel] = clip((rgb[channel] - job->lut->lo[channel]) /
                               (job->lut->hi[channel] - job->lut->lo[channel]));
    Lut3dCube cube = {job->lut->size, job->lut->v};
    lut3d_sample(&cube, sample[0], sample[1], sample[2], mapped);
    for (int channel = 0; channel < 3; ++channel)
        rgb[channel] = clip(rgb[channel] + job->strength * (mapped[channel] - rgb[channel]));

    float luma = matrix->kr * rgb[0] + matrix->kg * rgb[1] + matrix->kb * rgb[2];
    return (Color){(rgb[2] - luma) / matrix->blue_scale,
                   (rgb[0] - luma) / matrix->red_scale,
                   job->limited ? q(16.f + 219.f * luma) : q(255.f * luma)};
}

static void palette_free(Palette *palette) {
    free(palette->uv_rows);
    free(palette->indices);
    free(palette->colors);
    *palette = (Palette){0};
}

/* Map the exact 24-bit (U,V,Y) codes of this frame. Rows are initialized
 * only when observed. Float chroma is averaged in source order during scatter,
 * so deduplication never quantizes a sample before the original 2x2 average. */
static int palette_build(Palette *palette, const Job *job) {
    size_t pixels = (size_t)job->w * job->h;
    if (pixels < MIN_PALETTE_PIXELS || job->matrix != 601 || job->limited) return 0;
    palette->uv_rows = calloc(UV_CODES, sizeof(*palette->uv_rows));
    palette->indices = malloc((size_t)MAX_PALETTE_ROWS * Y_CODES * sizeof(*palette->indices));
    palette->colors = malloc(MAX_PALETTE_COLORS * sizeof(*palette->colors));
    uint32_t *keys = malloc(MAX_PALETTE_COLORS * sizeof(*keys));
    if (!palette->uv_rows || !palette->indices || !palette->colors || !keys) goto fallback;

    unsigned rows = 0, colors = 0;
    for (unsigned y = 0; y < job->h; y += 2) {
        const uint8_t *luma = job->in + (size_t)y * job->w;
        const uint8_t *uv = job->in + pixels + (size_t)(y / 2) * job->w;
        for (unsigned x = 0; x < job->w; x += 2) {
            unsigned key = ((unsigned)uv[x] << 8) | uv[x + 1];
            unsigned row = palette->uv_rows[key];
            if (!row) {
                if (rows == MAX_PALETTE_ROWS) goto fallback;
                row = ++rows;
                palette->uv_rows[key] = (uint16_t)row;
                memset(palette->indices + (size_t)(row - 1) * Y_CODES, 0,
                       Y_CODES * sizeof(*palette->indices));
            }
            uint32_t *indices = palette->indices + (size_t)(row - 1) * Y_CODES;
            uint8_t codes[4] = {luma[x], luma[x + 1], luma[job->w + x], luma[job->w + x + 1]};
            for (unsigned i = 0; i < 4; ++i) {
                uint8_t code = codes[i];
                if (indices[code]) continue;
                if (colors == MAX_PALETTE_COLORS) goto fallback;
                keys[colors] = (key << 8) | code;
                indices[code] = ++colors;
            }
        }
    }

    PhotoMatrix matrix = matrix_for(job->matrix);
    for (unsigned i = 0; i < colors; ++i) {
        uint32_t key = keys[i];
        float u = ((float)(key >> 16) - 128.f) / 255.f;
        float v = ((float)((key >> 8) & 255u) - 128.f) / 255.f;
        palette->colors[i] = transform(job, &matrix, (uint8_t)key, u, v);
    }
    free(keys);
    return 1;

fallback:
    free(keys);
    palette_free(palette);
    return 0;
}

static void *scatter(void *arg) {
    const Job *job = arg;
    const Palette *palette = job->palette;
    size_t pixels = (size_t)job->w * job->h;
    for (unsigned y = job->y0; y < job->y1; y += 2) {
        size_t y_start = (size_t)y * job->w;
        size_t uv_start = pixels + (size_t)(y / 2) * job->w;
        for (unsigned x = 0; x < job->w; x += 2) {
            unsigned key = ((unsigned)job->in[uv_start + x] << 8) | job->in[uv_start + x + 1];
            unsigned row = palette->uv_rows[key];
            const uint32_t *indices = palette->indices + (size_t)(row - 1) * Y_CODES;
            float cb = 0.f, cr = 0.f;
            for (unsigned dy = 0; dy < 2; ++dy) {
                for (unsigned dx = 0; dx < 2; ++dx) {
                    size_t index = y_start + (size_t)dy * job->w + x + dx;
                    const Color *color = &palette->colors[indices[job->in[index]] - 1];
                    job->out[index] = color->y;
                    cb += color->cb;
                    cr += color->cr;
                }
            }
            job->out[uv_start + x] = q(128.f + 255.f * cb * .25f);
            job->out[uv_start + x + 1] = q(128.f + 255.f * cr * .25f);
        }
    }
    return NULL;
}

static void *run(void *arg) {
    Job *job = arg;
    PhotoMatrix matrix = matrix_for(job->matrix);
    size_t uv_offset = (size_t)job->w * job->h;
    const uint8_t *in_uv = job->in + uv_offset;
    uint8_t *out_uv = job->out + uv_offset;

    for (unsigned y = job->y0; y < job->y1; y += 2) {
        for (unsigned x = 0; x < job->w; x += 2) {
            size_t uv_index = (size_t)(y / 2) * job->w + x;
            float raw_u = (float)in_uv[uv_index] - 128.f;
            float raw_v = (float)in_uv[uv_index + 1] - 128.f;
            float u = job->limited ? raw_u / 224.f : raw_u / 255.f;
            float v = job->limited ? raw_v / 224.f : raw_v / 255.f;
            float cb = 0.f, cr = 0.f;
            for (unsigned dy = 0; dy < 2; ++dy) {
                for (unsigned dx = 0; dx < 2; ++dx) {
                    size_t index = (size_t)(y + dy) * job->w + x + dx;
                    Color color = transform(job, &matrix, job->in[index], u, v);
                    job->out[index] = color.y;
                    cb += color.cb;
                    cr += color.cr;
                }
            }
            float scale = job->limited ? 224.f : 255.f;
            out_uv[uv_index] = q(128.f + scale * cb * .25f);
            out_uv[uv_index + 1] = q(128.f + scale * cr * .25f);
        }
    }
    return NULL;
}

int a5_photo_lut_nv12_file(const char *input,const char *output,unsigned w,unsigned h,const char *lut,int strength,int matrix,int limited,int threads) {
    if(!input||!output||!lut||!w||!h||(w&1)||(h&1)||w>8192||h>6144||strength<0||strength>100||(matrix!=601&&matrix!=709)||(limited!=0&&limited!=1)||threads<1||threads>8||!strcmp(input,output)) return -1;
    size_t n=(size_t)w*h*3/2; struct stat st; int in=-1,out=-1, made=0, rc=-1; uint8_t *src=NULL,*dst=NULL; A5Lut L={0};
    pthread_t th[8]; Job jobs[8]; unsigned created=0; Palette palette={0};
    int palette_ok=0;
#ifdef A5_LUT_PROFILE
    const char *process_name="none";
    double p0=a5_prof_ms(), p_load=0, p_read=0, p_palette=0, p_process=0, p_write=0;
#endif
    in=open(input,O_RDONLY|O_NOFOLLOW); if(in<0||fstat(in,&st)||!S_ISREG(st.st_mode)||st.st_size!=(off_t)n) goto done;
    if(load_lut(lut,&L)) goto done;
#ifdef A5_LUT_PROFILE
    p_load=a5_prof_ms();
#endif
    src=malloc(n); dst=malloc(n); if(!src||!dst||read_all(in,src,n)) goto done;
#ifdef A5_LUT_PROFILE
    p_read=a5_prof_ms();
#endif
    out=open(output,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600); if(out<0) goto done; made=1;
    if(strength==0 || identity(&L)) { if(write_all(out,src,n)||fsync(out)||close(out)) goto done; out=-1; rc=0; goto done; }
    Job frame = {src,dst,w,h,0,h,&L,strength/100.f,matrix,limited,&palette};
    palette_ok=palette_build(&palette, &frame);
#ifdef A5_LUT_PROFILE
    process_name=palette_ok?"palette":"scalar";
    p_palette=a5_prof_ms();
#endif
    void *(*process_rows)(void *) = palette_ok ? scatter : run;
    /* Worker ranges cover every complete 2x2 block and write all Y and UV bytes. */
    unsigned rows = h / 2, nt = (unsigned)threads;
    if (nt > rows) nt = rows;
    for (unsigned i = 0; i < nt; ++i) {
        jobs[i] = frame;
        jobs[i].y0 = (rows * i / nt) * 2;
        jobs[i].y1 = (rows * (i + 1) / nt) * 2;
        if (pthread_create(&th[i], NULL, process_rows, &jobs[i])) goto done;
        created++;
    }
    for (unsigned i = 0; i < created; ++i) pthread_join(th[i], NULL);
    created = 0;
#ifdef A5_LUT_PROFILE
    p_process=a5_prof_ms();
#endif
    if (write_all(out,dst,n)) goto done;
    if(fsync(out)||close(out)) goto done; out=-1; rc=0;
#ifdef A5_LUT_PROFILE
    p_write=a5_prof_ms();
    A5_PROF("LUT_PROFILE w=%u h=%u threads=%u path=%s load_ms=%.2f read_ms=%.2f palette_ms=%.2f process_ms=%.2f write_ms=%.2f total_ms=%.2f\n", w,h,threads,process_name,p_load-p0,p_read-p_load,p_palette-p_read,p_process-p_palette,p_write-p_process,p_write-p0);
#endif
done: for(unsigned i=0;i<created;i++) pthread_join(th[i],NULL); if(in>=0)close(in);if(out>=0)close(out);if(rc&&made)unlink(output);palette_free(&palette);free(src);free(dst);free_lut(&L);return rc;
}
