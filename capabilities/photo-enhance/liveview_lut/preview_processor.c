#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include "preview_processor.h"

#include "../lut3d_runtime/lut3d.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __linux__
#include <sched.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#endif

#ifndef O_NOFOLLOW
#define O_NOFOLLOW 0
#endif
#ifndef O_CLOEXEC
#define O_CLOEXEC 0
#endif

enum { A5LT_HEADER_BYTES = 40, A5LT_MAX_SIDE = 65, PREVIEW_WORKERS = 4,
       CACHED_RENDER_WORKERS = 3 };

typedef struct {
    int side;
    float lo[3];
    float hi[3];
    float *values;
} A5Lut;

enum { CACHE_ENTRIES = 256 * 256 * 256, CACHE_BYTES = CACHE_ENTRIES * 4 };
enum { SPARSE_ENTRIES = 65536, SPARSE_BAD_FRAMES = 3,
       SPARSE_MIN_PIXELS = 4096, SPARSE_MISS_LIMIT = 8192 };
enum { SPARSE_UV_PAGE_BITS = 11, SPARSE_UV_PAGES = 1 << SPARSE_UV_PAGE_BITS };

typedef struct {
    uint32_t key;
    uint32_t rgba;
} SparseEntry;

typedef struct {
    uint32_t key;
    uint32_t valid[8];
    uint32_t rgba[256];
} SparseUVPage;

typedef struct {
    char *path;
    int64_t size;
    int64_t mtime_sec;
    long mtime_nsec;
    int strength;
    int matrix;
    int limited;
} CacheKey;

typedef struct CacheTable {
    CacheKey key;
    uint32_t *pixels; /* ((U * 256 + V) * 256) + Y; native RGBA byte order */
    unsigned refs;    /* context active reference plus scoped render leases */
    uint64_t request_id;
} CacheTable;

typedef struct {
    CacheKey key;
    A5Lut lut; /* immutable deep snapshot: never borrow preview->lut */
    uint64_t request_id;
} CacheJob;

typedef struct {
    const CacheTable *table;
    const uint8_t *y;
    const uint8_t *uv;
    uint8_t *rgba;
    uint8_t *front_rgba; /* optional paired horizontal mirror */
    unsigned width;
    unsigned height;
    unsigned stride_y;
    unsigned stride_uv;
    size_t rgba_stride;
    const A5Lut *sparse_lut;
    float strength;
    int matrix;
    int limited;
    uint32_t sparse_stamp;
    int sparse_uv;
} CachedRenderJob;

typedef struct {
    A5Preview *preview;
    unsigned index;
} CachedRenderWorker;

struct A5Preview {
    A5Lut lut;
    char *path;
    off_t size;
    time_t mtime_sec;
    long mtime_nsec;
    pthread_mutex_t cache_lock;
    pthread_cond_t cache_cond;
    pthread_t cache_thread;
    int cache_thread_started;
    int cache_enabled;
    int cache_stopping;
    uint64_t cache_request_id;
    CacheKey cache_requested_key;
    int cache_requested_valid;
    CacheJob *cache_pending;
    CacheTable *cache_active;
    A5PreviewCacheStats cache_stats;
    SparseEntry *sparse_entries;
    SparseUVPage *sparse_uv_pages;
    CacheKey sparse_key;
    uint32_t sparse_stamp;
    unsigned sparse_bad_frames;
    int sparse_dense;
    A5PreviewSparseStats sparse_stats;
    uint64_t worker_misses[CACHED_RENDER_WORKERS];
    pthread_mutex_t render_lock;
    pthread_mutex_t render_submit_lock;
    pthread_cond_t render_cond;
    pthread_t render_threads[CACHED_RENDER_WORKERS];
    CachedRenderWorker render_workers[CACHED_RENDER_WORKERS];
    CachedRenderJob render_job;
    uint64_t render_generation;
    unsigned render_active;
    unsigned render_threads_started;
    int render_pool_stopping;
    int render_pool_failed;
};

typedef struct {
    const uint8_t *y;
    const uint8_t *uv;
    uint8_t *rgba;
    unsigned width;
    unsigned y_start;
    unsigned y_end;
    unsigned stride_y;
    unsigned stride_uv;
    size_t rgba_stride;
    const A5Lut *lut;
    float strength;
    int matrix;
    int limited;
} RenderJob;

static void message(char *buf, size_t len, const char *format, ...)
{
    va_list args;
    if (buf == NULL || len == 0) return;
    va_start(args, format);
    (void)vsnprintf(buf, len, format, args);
    va_end(args);
}

static float clip01(float value)
{
    return value < 0.0f ? 0.0f : (value > 1.0f ? 1.0f : value);
}

static uint8_t quantize(float value)
{
    value = floorf(value + 0.5f);
    return (uint8_t)(value < 0.0f ? 0 : (value > 255.0f ? 255 : value));
}

static uint32_t little_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static float little_float(const uint8_t *p)
{
    uint32_t bits = little_u32(p);
    float value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

static int read_all(int fd, uint8_t *data, size_t size)
{
    while (size != 0) {
        ssize_t got = read(fd, data, size);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) return -1;
        data += got;
        size -= (size_t)got;
    }
    return 0;
}

static void free_lut(A5Lut *lut)
{
    free(lut->values);
    memset(lut, 0, sizeof(*lut));
}

static void stat_mtime(const struct stat *st, time_t *sec, long *nsec)
{
    *sec = st->st_mtime;
    /* Some bundled Zig Darwin/Linux sysroots expose only seconds.  The 64-bit
     * seconds value plus size deliberately mirrors the production validator;
     * a cache table can therefore never be considered newer than its resource. */
    *nsec = 0;
}

static char *copy_path(const char *path)
{
    size_t length = strlen(path) + 1u;
    char *copy = malloc(length);
    if (copy != NULL) memcpy(copy, path, length);
    return copy;
}

static void cache_key_free(CacheKey *key)
{
    free(key->path);
    memset(key, 0, sizeof(*key));
}

static int cache_key_copy(CacheKey *to, const CacheKey *from)
{
    *to = *from;
    to->path = copy_path(from->path);
    return to->path == NULL ? -1 : 0;
}

static int cache_key_equal(const CacheKey *a, const CacheKey *b)
{
    return a->size == b->size && a->mtime_sec == b->mtime_sec &&
           a->mtime_nsec == b->mtime_nsec && a->strength == b->strength &&
           a->matrix == b->matrix && a->limited == b->limited &&
           strcmp(a->path, b->path) == 0;
}

static void cache_job_free(CacheJob *job)
{
    if (job == NULL) return;
    cache_key_free(&job->key);
    free_lut(&job->lut);
    free(job);
}

static void cache_table_free(CacheTable *table)
{
    if (table == NULL) return;
    cache_key_free(&table->key);
    free(table->pixels);
    free(table);
}

static uint64_t monotonic_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static void rgba_from_yuv_lut(const A5Lut *lut, float strength, int matrix, int limited,
                              uint8_t y8, uint8_t u8, uint8_t v8, uint8_t out[4])
{
    float kr = matrix == 601 ? 0.299f : 0.2126f;
    float kb = matrix == 601 ? 0.114f : 0.0722f;
    float kg = 1.0f - kr - kb;
    float yy, cb, cr, rgb[3];
    if (limited) {
        yy = ((float)y8 - 16.0f) / 219.0f;
        cb = ((float)u8 - 128.0f) / 224.0f;
        cr = ((float)v8 - 128.0f) / 224.0f;
    } else {
        yy = (float)y8 / 255.0f;
        cb = ((float)u8 - 128.0f) / 255.0f;
        cr = ((float)v8 - 128.0f) / 255.0f;
    }
    rgb[0] = yy + 2.0f * (1.0f - kr) * cr;
    rgb[2] = yy + 2.0f * (1.0f - kb) * cb;
    rgb[1] = (yy - kr * rgb[0] - kb * rgb[2]) / kg;
    for (int channel = 0; channel < 3; ++channel) rgb[channel] = clip01(rgb[channel]);
    if (strength != 0.0f) {
        float sample[3], mapped[3];
        Lut3dCube cube = {lut->side, lut->values};
        for (int channel = 0; channel < 3; ++channel)
            sample[channel] = clip01((rgb[channel] - lut->lo[channel]) /
                                     (lut->hi[channel] - lut->lo[channel]));
        lut3d_sample(&cube, sample[0], sample[1], sample[2], mapped);
        for (int channel = 0; channel < 3; ++channel)
            rgb[channel] = clip01(rgb[channel] + strength * (mapped[channel] - rgb[channel]));
    }
    out[0] = quantize(rgb[0] * 255.0f);
    out[1] = quantize(rgb[1] * 255.0f);
    out[2] = quantize(rgb[2] * 255.0f);
    out[3] = 255;
}

static int cache_cancelled(A5Preview *preview, uint64_t request_id)
{
    int cancelled;
    pthread_mutex_lock(&preview->cache_lock);
    cancelled = preview->cache_stopping || !preview->cache_enabled ||
                preview->cache_request_id != request_id;
    pthread_mutex_unlock(&preview->cache_lock);
    return cancelled;
}

static CacheTable *cache_build(A5Preview *preview, const CacheJob *job, int *cancelled)
{
    CacheTable *table = calloc(1, sizeof(*table));
    uint64_t started = monotonic_ms();
    if (table == NULL) return NULL;
    pthread_mutex_lock(&preview->cache_lock); preview->cache_stats.build_started++; pthread_mutex_unlock(&preview->cache_lock);
    table->key = job->key;
    table->key.path = copy_path(job->key.path);
    table->pixels = malloc(CACHE_BYTES);
    if (table->key.path == NULL || table->pixels == NULL) { cache_table_free(table); return NULL; }
    for (unsigned u = 0; u < 256; ++u) {
        for (unsigned v = 0; v < 256; ++v) {
            size_t base = ((size_t)u * 256u + v) * 256u;
            for (unsigned y = 0; y < 256; ++y) {
                uint8_t rgba[4];
                if ((y & 0x3fffu) == 0 && cache_cancelled(preview, job->request_id)) {
                    *cancelled = 1; cache_table_free(table); return NULL;
                }
                rgba_from_yuv_lut(&job->lut, (float)job->key.strength / 100.0f,
                                  job->key.matrix, job->key.limited, (uint8_t)y,
                                  (uint8_t)u, (uint8_t)v, rgba);
                memcpy(&table->pixels[base + y], rgba, sizeof(rgba));
            }
        }
    }
    pthread_mutex_lock(&preview->cache_lock);
    preview->cache_stats.build_ms += monotonic_ms() - started;
    pthread_mutex_unlock(&preview->cache_lock);
    return table;
}

static void *cache_builder(void *opaque)
{
    A5Preview *preview = opaque;
#ifdef __linux__
    (void)setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), 10);
#endif
    for (;;) {
        CacheJob *job;
        CacheTable *built;
        CacheTable *old = NULL;
        int cancelled = 0;
        int accepted = 0;
        pthread_mutex_lock(&preview->cache_lock);
        while (!preview->cache_stopping && preview->cache_pending == NULL)
            (void)pthread_cond_wait(&preview->cache_cond, &preview->cache_lock);
        if (preview->cache_stopping) { pthread_mutex_unlock(&preview->cache_lock); break; }
        job = preview->cache_pending;
        preview->cache_pending = NULL;
        pthread_mutex_unlock(&preview->cache_lock);
        built = cache_build(preview, job, &cancelled);
        pthread_mutex_lock(&preview->cache_lock);
        if (cancelled) preview->cache_stats.cancel++;
        if (built != NULL && !preview->cache_stopping && preview->cache_enabled &&
            preview->cache_request_id == job->request_id) {
            old = preview->cache_active;
            preview->cache_active = built;
            built->refs = 1;
            built->request_id = job->request_id;
            preview->cache_stats.ready = 1;
            preview->cache_stats.bytes = CACHE_BYTES;
            if (old != NULL && --old->refs != 0) old = NULL;
            accepted = 1;
        }
        if (!accepted && preview->cache_requested_valid &&
            preview->cache_request_id == job->request_id) {
            cache_key_free(&preview->cache_requested_key);
            preview->cache_requested_valid = 0; /* allocation failure may retry next frame */
        }
        pthread_cond_broadcast(&preview->cache_cond);
        pthread_mutex_unlock(&preview->cache_lock);
        cache_table_free(old);
        if (!accepted) cache_table_free(built);
        cache_job_free(job);
    }
    return NULL;
}

/* Keep the last decoded LUT available for its owning context, but never leave
 * its cache key valid after that same pathname failed to load.  This makes a
 * temporarily unmounted/reappearing resource revalidate on the next frame. */
static void invalidate_same_path_cache(A5Preview *preview, const char *path)
{
    if (preview->path != NULL && path != NULL && strcmp(preview->path, path) == 0) {
        preview->size = (off_t)-1;
        preview->mtime_sec = 0;
        preview->mtime_nsec = 0;
    }
}

static int load_lut(A5Preview *preview, const char *path, char *err, size_t errlen)
{
    struct stat before, opened;
    time_t sec;
    long nsec;
    int fd = -1;
    uint8_t header[A5LT_HEADER_BYTES];
    A5Lut candidate = {0};
    char *path_copy = NULL;
    size_t count;
    size_t bytes;

    if (path == NULL) {
        message(err, errlen, "A5LT path missing");
        invalidate_same_path_cache(preview, path);
        return A5_PREVIEW_RESOURCE_ERROR;
    }
    if (stat(path, &before) != 0 || !S_ISREG(before.st_mode)) {
        message(err, errlen, "A5LT stat failed: %s", strerror(errno));
        invalidate_same_path_cache(preview, path);
        return A5_PREVIEW_RESOURCE_ERROR;
    }
    stat_mtime(&before, &sec, &nsec);
    if (preview->path != NULL && strcmp(preview->path, path) == 0 &&
        preview->size == before.st_size && preview->mtime_sec == sec &&
        preview->mtime_nsec == nsec) return 0;

    fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0 || fstat(fd, &opened) != 0 || !S_ISREG(opened.st_mode) ||
        read_all(fd, header, sizeof(header)) != 0 ||
        memcmp(header, "A5LT", 4) != 0 || little_u32(header + 4) != 1 ||
        little_u32(header + 12) != 0) {
        message(err, errlen, "invalid A5LT header");
        goto resource_fail;
    }
    candidate.side = (int)little_u32(header + 8);
    if (candidate.side < 2 || candidate.side > A5LT_MAX_SIDE) {
        message(err, errlen, "invalid A5LT dimension");
        goto resource_fail;
    }
    for (int channel = 0; channel < 3; ++channel) {
        candidate.lo[channel] = little_float(header + 16 + channel * 4);
        candidate.hi[channel] = little_float(header + 28 + channel * 4);
        if (!isfinite(candidate.lo[channel]) || !isfinite(candidate.hi[channel]) ||
            candidate.lo[channel] >= candidate.hi[channel]) {
            message(err, errlen, "invalid A5LT domain");
            goto resource_fail;
        }
    }
    count = (size_t)candidate.side * candidate.side * candidate.side * 3u;
    bytes = count * sizeof(*candidate.values);
    if (opened.st_size != (off_t)(A5LT_HEADER_BYTES + bytes)) {
        message(err, errlen, "A5LT exact-size check failed");
        goto resource_fail;
    }
    candidate.values = malloc(bytes);
    if (candidate.values == NULL) {
        message(err, errlen, "out of memory");
        goto generic_fail;
    }
    if (read_all(fd, (uint8_t *)candidate.values, bytes) != 0) {
        message(err, errlen, "A5LT read failed");
        goto resource_fail;
    }
    for (size_t index = 0; index < count; ++index) {
        if (!isfinite(candidate.values[index])) {
            message(err, errlen, "A5LT contains non-finite float");
            goto resource_fail;
        }
    }
    path_copy = copy_path(path);
    if (path_copy == NULL) {
        message(err, errlen, "out of memory");
        goto generic_fail;
    }
    (void)close(fd);
    free_lut(&preview->lut);
    free(preview->path);
    preview->lut = candidate;
    preview->path = path_copy;
    preview->size = opened.st_size;
    stat_mtime(&opened, &preview->mtime_sec, &preview->mtime_nsec);
    return 0;

resource_fail:
    if (fd >= 0) (void)close(fd);
    free(path_copy);
    free_lut(&candidate);
    invalidate_same_path_cache(preview, path);
    return A5_PREVIEW_RESOURCE_ERROR;

generic_fail:
    if (fd >= 0) (void)close(fd);
    free(path_copy);
    free_lut(&candidate);
    invalidate_same_path_cache(preview, path);
    return A5_PREVIEW_GENERIC_ERROR;
}

static void render_pixel(const RenderJob *job, unsigned x, unsigned y)
{
    size_t uv_index = (size_t)(y / 2u) * job->stride_uv + (x & ~1u);
    rgba_from_yuv_lut(job->lut, job->strength, job->matrix, job->limited,
                      job->y[(size_t)y * job->stride_y + x], job->uv[uv_index],
                      job->uv[uv_index + 1], job->rgba + (size_t)y * job->rgba_stride + (size_t)x * 4u);
}

static void *render_rows(void *opaque)
{
    const RenderJob *job = opaque;
    for (unsigned y = job->y_start; y < job->y_end; ++y) {
        for (unsigned x = 0; x < job->width; ++x) render_pixel(job, x, y);
    }
    return NULL;
}

static CacheJob *cache_job_snapshot(const A5Preview *preview, const char *path, int strength,
                                    int matrix, int limited)
{
    CacheJob *job = calloc(1, sizeof(*job));
    size_t values_bytes = 0;
    if (job == NULL) return NULL;
    job->key.path = copy_path(path == NULL ? "" : path);
    job->key.size = strength == 0 ? 0 : (int64_t)preview->size;
    job->key.mtime_sec = strength == 0 ? 0 : (int64_t)preview->mtime_sec;
    job->key.mtime_nsec = strength == 0 ? 0 : preview->mtime_nsec;
    job->key.strength = strength;
    job->key.matrix = matrix;
    job->key.limited = limited;
    if (job->key.path == NULL) { cache_job_free(job); return NULL; }
    if (strength != 0) {
        job->lut = preview->lut;
        job->lut.values = NULL;
        values_bytes = (size_t)job->lut.side * job->lut.side * job->lut.side * 3u * sizeof(float);
        job->lut.values = malloc(values_bytes);
        if (job->lut.values == NULL) { cache_job_free(job); return NULL; }
        memcpy(job->lut.values, preview->lut.values, values_bytes);
    }
    return job;
}

static CacheTable *cache_lease_or_request(A5Preview *preview, const char *path, int strength,
                                          int matrix, int limited)
{
    CacheJob *fresh;
    CacheTable *table = NULL;
    CacheKey probe = {(char *)(path == NULL ? "" : path), strength == 0 ? 0 : (int64_t)preview->size,
                      strength == 0 ? 0 : (int64_t)preview->mtime_sec, strength == 0 ? 0 : preview->mtime_nsec,
                      strength, matrix, limited};
    if (!preview->cache_enabled) return NULL;
    pthread_mutex_lock(&preview->cache_lock);
    if (preview->cache_active != NULL && cache_key_equal(&preview->cache_active->key, &probe)) {
        if (!preview->cache_requested_valid || !cache_key_equal(&preview->cache_requested_key, &probe)) {
            cache_job_free(preview->cache_pending);
            preview->cache_pending = NULL;
            cache_key_free(&preview->cache_requested_key);
            ++preview->cache_request_id; /* cancel even if key allocation fails */
            if (cache_key_copy(&preview->cache_requested_key, &probe) == 0) {
                preview->cache_requested_valid = 1;
                /* A is active again: cancellation token makes B stale, no A rebuild. */
                pthread_cond_signal(&preview->cache_cond);
            } else preview->cache_requested_valid = 0;
        }
        table = preview->cache_active;
        ++table->refs; preview->cache_stats.hits++;
        pthread_mutex_unlock(&preview->cache_lock); return table;
    }
    if (preview->cache_requested_valid && cache_key_equal(&preview->cache_requested_key, &probe)) {
        preview->cache_stats.misses++; pthread_mutex_unlock(&preview->cache_lock); return NULL;
    }
    pthread_mutex_unlock(&preview->cache_lock);
    fresh = cache_job_snapshot(preview, path, strength, matrix, limited);
    if (fresh == NULL) return NULL; /* allocation failure retains full-float fallback */
    pthread_mutex_lock(&preview->cache_lock); preview->cache_stats.snapshot_count++; pthread_mutex_unlock(&preview->cache_lock);
    pthread_mutex_lock(&preview->cache_lock);
    /* An old active table may match while a newer style is building.  A render
     * back to the old key is itself the latest request, so it must cancel that
     * stale build rather than merely borrowing the old table forever. */
    if (preview->cache_active != NULL && cache_key_equal(&preview->cache_active->key, &fresh->key) &&
        (!preview->cache_requested_valid || cache_key_equal(&preview->cache_requested_key, &fresh->key))) {
        table = preview->cache_active;
        ++table->refs;
        preview->cache_stats.hits++;
        pthread_mutex_unlock(&preview->cache_lock);
        cache_job_free(fresh);
        return table;
    }
    preview->cache_stats.misses++;
    if (!preview->cache_requested_valid ||
        !cache_key_equal(&preview->cache_requested_key, &fresh->key)) {
        cache_job_free(preview->cache_pending);
        preview->cache_pending = fresh;
        fresh = NULL;
        ++preview->cache_request_id; /* newest request cancels an in-flight table */
        preview->cache_stats.ready = 0;
        preview->cache_pending->request_id = preview->cache_request_id;
        cache_key_free(&preview->cache_requested_key);
        if (cache_key_copy(&preview->cache_requested_key, &preview->cache_pending->key) != 0) {
            /* Cannot track a request safely without its immutable key.  Keep
             * baseline rendering and let a subsequent frame retry. */
            cache_job_free(preview->cache_pending);
            preview->cache_pending = NULL;
            preview->cache_requested_valid = 0;
        } else {
            preview->cache_requested_valid = 1;
        }
        pthread_cond_signal(&preview->cache_cond);
    }
    pthread_mutex_unlock(&preview->cache_lock);
    cache_job_free(fresh);
    return NULL;
}

static void cache_release(A5Preview *preview, CacheTable *table)
{
    CacheTable *reclaim = NULL;
    pthread_mutex_lock(&preview->cache_lock);
    if (--table->refs == 0) reclaim = table;
    pthread_mutex_unlock(&preview->cache_lock);
    cache_table_free(reclaim);
}

static void render_cached_nv12_rows(const CacheTable *table, const uint8_t *y, const uint8_t *uv,
                                    unsigned width, unsigned row_start, unsigned row_end,
                                    unsigned stride_y, unsigned stride_uv, uint8_t *rgba,
                                    size_t rgba_stride)
{
    /* NV12 gives one UV pair to each 2x2 block.  UV-major table order makes
     * four adjacent Y reads a 1 KiB neighborhood; memcpy tolerates unaligned
     * output and avoids aliasing/alignment assumptions. */
    for (unsigned row = row_start; row < row_end; row += 2) {
        for (unsigned col = 0; col < width; col += 2) {
            size_t uv_index = (size_t)(row / 2u) * stride_uv + col;
            size_t base = ((size_t)uv[uv_index] * 256u + uv[uv_index + 1]) * 256u;
            for (unsigned dy = 0; dy < 2; ++dy) for (unsigned dx = 0; dx < 2; ++dx) {
                uint32_t pixel = table->pixels[base + y[(size_t)(row + dy) * stride_y + col + dx]];
                memcpy(rgba + (size_t)(row + dy) * rgba_stride + (size_t)(col + dx) * 4u, &pixel, sizeof(pixel));
            }
        }
    }
}

/* Cache-hit pair only: select this once per worker, never per pixel, so the
 * legacy rear renderer retains its original hot inner loop. */
static void render_cached_nv12_rows_pair(const CacheTable *table, const uint8_t *y, const uint8_t *uv,
                                         unsigned width, unsigned row_start, unsigned row_end,
                                         unsigned stride_y, unsigned stride_uv, uint8_t *rgba,
                                         uint8_t *front_rgba)
{
    for (unsigned row = row_start; row < row_end; row += 2) {
        for (unsigned col = 0; col < width; col += 2) {
            size_t uv_index = (size_t)(row / 2u) * stride_uv + col;
            size_t base = ((size_t)uv[uv_index] * 256u + uv[uv_index + 1]) * 256u;
            for (unsigned dy = 0; dy < 2; ++dy) for (unsigned dx = 0; dx < 2; ++dx) {
                uint32_t pixel = table->pixels[base + y[(size_t)(row + dy) * stride_y + col + dx]];
                memcpy(rgba + ((size_t)(row + dy) * width + col + dx) * 4u, &pixel, sizeof(pixel));
                memcpy(front_rgba + ((size_t)(row + dy) * width + width - 1u - col - dx) * 4u,
                       &pixel, sizeof(pixel));
            }
        }
    }
}

static void render_cached_nv12(const CacheTable *table, const uint8_t *y, const uint8_t *uv,
                               unsigned width, unsigned height, unsigned stride_y,
                               unsigned stride_uv, uint8_t *rgba, size_t rgba_stride)
{
    render_cached_nv12_rows(table, y, uv, width, 0, height, stride_y, stride_uv, rgba, rgba_stride);
}

static void render_cached_nv12_pair(const CacheTable *table, const uint8_t *y, const uint8_t *uv,
                                    unsigned width, unsigned height, unsigned stride_y,
                                    unsigned stride_uv, uint8_t *rgba, uint8_t *front_rgba)
{
    render_cached_nv12_rows_pair(table, y, uv, width, 0, height, stride_y, stride_uv, rgba, front_rgba);
}

static uint64_t render_sparse_nv12_rows(const CachedRenderJob *job, SparseEntry *entries,
                                        unsigned row_start, unsigned row_end)
{
    uint64_t misses = 0;
    for (unsigned row = row_start; row < row_end; row += 2) {
        const uint8_t *uv = job->uv + (size_t)(row / 2u) * job->stride_uv;
        const uint8_t *luma = job->y + (size_t)row * job->stride_y;
        uint8_t *rgba = job->rgba + (size_t)row * job->rgba_stride;
        for (unsigned col = 0; col < job->width; col += 2) {
            unsigned u = uv[col], v = uv[col + 1];
            uint32_t chroma = (u << 16) | (v << 8);
            for (unsigned dy = 0; dy < 2; ++dy) {
                for (unsigned dx = 0; dx < 2; ++dx) {
                    unsigned x = col + dx;
                    unsigned y = luma[(size_t)dy * job->stride_y + x];
                    uint32_t code = chroma | y;
                    uint32_t pixel;
                    if (entries != NULL) {
                        uint32_t index = (code * UINT32_C(2654435761)) >> 16;
                        SparseEntry *entry = &entries[index];
                        uint32_t key = code | job->sparse_stamp;
                        if (entry->key != key) {
                            rgba_from_yuv_lut(job->sparse_lut, job->strength, job->matrix,
                                              job->limited, y, u, v, (uint8_t *)&entry->rgba);
                            entry->key = key;
                            ++misses;
                        }
                        pixel = entry->rgba;
                    } else {
                        rgba_from_yuv_lut(job->sparse_lut, job->strength, job->matrix,
                                          job->limited, y, u, v, (uint8_t *)&pixel);
                        ++misses;
                    }
                    memcpy(rgba + (size_t)dy * job->rgba_stride + (size_t)x * 4u, &pixel, 4);
                    if (job->front_rgba != NULL)
                        memcpy(job->front_rgba + ((size_t)(row + dy) * job->width +
                               job->width - 1u - x) * 4u, &pixel, 4);
                }
            }
        }
        uint64_t processed = (uint64_t)(row + 2u - row_start) * job->width;
        /* Let a high-entropy stripe finish with the exact scalar calculation.
         * Pollute at most one row pair beyond the failed reuse threshold. */
        if (misses >= SPARSE_MISS_LIMIT && 2u * misses > processed) entries = NULL;
    }
    return misses;
}

static uint64_t render_sparse_uv_nv12_rows(const CachedRenderJob *job, SparseUVPage *pages,
                                           unsigned row_start, unsigned row_end)
{
    uint64_t misses = 0;
    for (unsigned row = row_start; row < row_end; row += 2) {
        const uint8_t *uv = job->uv + (size_t)(row / 2u) * job->stride_uv;
        const uint8_t *luma = job->y + (size_t)row * job->stride_y;
        uint8_t *rgba = job->rgba + (size_t)row * job->rgba_stride;
        for (unsigned col = 0; col < job->width; col += 2) {
            unsigned u = uv[col], v = uv[col + 1];
            SparseUVPage *page = NULL;
            if (pages != NULL) {
                uint32_t uv_code = (u << 8) | v;
                uint32_t index = (uv_code * UINT32_C(2654435761)) >> (32 - SPARSE_UV_PAGE_BITS);
                uint32_t key = uv_code | job->sparse_stamp;
                page = &pages[index];
                if (page->key != key) {
                    memset(page->valid, 0, sizeof(page->valid));
                    page->key = key;
                }
            }
            for (unsigned dy = 0; dy < 2; ++dy) {
                for (unsigned dx = 0; dx < 2; ++dx) {
                    unsigned x = col + dx;
                    unsigned y = luma[(size_t)dy * job->stride_y + x];
                    uint32_t pixel;
                    if (page != NULL) {
                        uint32_t *valid = &page->valid[y >> 5];
                        uint32_t bit = UINT32_C(1) << (y & 31u);
                        if ((*valid & bit) == 0) {
                            rgba_from_yuv_lut(job->sparse_lut, job->strength, job->matrix,
                                              job->limited, y, u, v, (uint8_t *)&page->rgba[y]);
                            *valid |= bit;
                            ++misses;
                        }
                        pixel = page->rgba[y];
                    } else {
                        rgba_from_yuv_lut(job->sparse_lut, job->strength, job->matrix,
                                          job->limited, y, u, v, (uint8_t *)&pixel);
                        ++misses;
                    }
                    memcpy(rgba + (size_t)dy * job->rgba_stride + (size_t)x * 4u, &pixel, 4);
                    if (job->front_rgba != NULL)
                        memcpy(job->front_rgba + ((size_t)(row + dy) * job->width +
                               job->width - 1u - x) * 4u, &pixel, 4);
                }
            }
        }
        uint64_t processed = (uint64_t)(row + 2u - row_start) * job->width;
        if (misses >= SPARSE_MISS_LIMIT && 2u * misses > processed) pages = NULL;
    }
    return misses;
}

static uint64_t render_sparse_stripe(A5Preview *preview, const CachedRenderJob *job,
                                     unsigned worker, unsigned row_start, unsigned row_end)
{
    if (job->sparse_uv)
        return render_sparse_uv_nv12_rows(job, preview->sparse_uv_pages + (size_t)worker * SPARSE_UV_PAGES,
                                          row_start, row_end);
    return render_sparse_nv12_rows(job, preview->sparse_entries + (size_t)worker * SPARSE_ENTRIES,
                                   row_start, row_end);
}

static void *cached_render_worker(void *opaque)
{
    CachedRenderWorker *worker = opaque;
    A5Preview *preview = worker->preview;
    uint64_t seen_generation = 0;
#ifdef __linux__
    cpu_set_t cpuset;
    CPU_ZERO(&cpuset);
    CPU_SET(worker->index, &cpuset);
    /* This is intentionally best-effort: an unavailable affinity API keeps
     * the inherited scheduler mask rather than failing preview rendering. */
    (void)pthread_setaffinity_np(pthread_self(), sizeof(cpuset), &cpuset);
#endif
    for (;;) {
        CachedRenderJob job;
        pthread_mutex_lock(&preview->render_lock);
        while (!preview->render_pool_stopping && seen_generation == preview->render_generation)
            (void)pthread_cond_wait(&preview->render_cond, &preview->render_lock);
        if (preview->render_pool_stopping) {
            pthread_mutex_unlock(&preview->render_lock);
            break;
        }
        seen_generation = preview->render_generation;
        job = preview->render_job;
        pthread_mutex_unlock(&preview->render_lock);

        {
            unsigned row_start = job.height * worker->index / CACHED_RENDER_WORKERS;
            unsigned row_end = job.height * (worker->index + 1u) / CACHED_RENDER_WORKERS;
            /* NV12 row pairs must remain together.  The caller validates even height,
             * and three workers receive [0, floor(h/3)), ...; round boundaries down. */
            row_start &= ~1u;
            row_end = worker->index + 1u == CACHED_RENDER_WORKERS ? job.height : row_end & ~1u;
            if (job.sparse_lut != NULL)
                preview->worker_misses[worker->index] = render_sparse_stripe(preview, &job,
                    worker->index, row_start, row_end);
            else if (job.front_rgba != NULL)
                render_cached_nv12_rows_pair(job.table, job.y, job.uv, job.width, row_start, row_end,
                                              job.stride_y, job.stride_uv, job.rgba, job.front_rgba);
            else
                render_cached_nv12_rows(job.table, job.y, job.uv, job.width, row_start, row_end,
                                        job.stride_y, job.stride_uv, job.rgba, job.rgba_stride);
        }
        pthread_mutex_lock(&preview->render_lock);
        if (--preview->render_active == 0) pthread_cond_broadcast(&preview->render_cond);
        pthread_mutex_unlock(&preview->render_lock);
    }
    return NULL;
}

static int cached_render_pool_start(A5Preview *preview)
{
    if (preview->render_threads_started != 0 || preview->render_pool_failed) return 0;
    for (unsigned index = 0; index < CACHED_RENDER_WORKERS; ++index) {
        preview->render_workers[index] = (CachedRenderWorker){preview, index};
        if (pthread_create(&preview->render_threads[index], NULL, cached_render_worker,
                           &preview->render_workers[index]) != 0) {
            pthread_mutex_lock(&preview->render_lock);
            preview->render_pool_stopping = 1;
            pthread_cond_broadcast(&preview->render_cond);
            pthread_mutex_unlock(&preview->render_lock);
            while (index != 0) (void)pthread_join(preview->render_threads[--index], NULL);
            preview->render_threads_started = 0;
            preview->render_pool_failed = 1;
            return -1;
        }
        ++preview->render_threads_started;
    }
    return 0;
}

static uint64_t render_pooled(A5Preview *preview, const CachedRenderJob *job)
{
    uint64_t misses = 0;
    pthread_mutex_lock(&preview->render_submit_lock);
    if (job->height < CACHED_RENDER_WORKERS || preview->render_threads_started != CACHED_RENDER_WORKERS) {
        if (job->sparse_lut != NULL)
            misses = render_sparse_stripe(preview, job, 0, 0, job->height);
        else if (job->front_rgba != NULL)
            render_cached_nv12_pair(job->table, job->y, job->uv, job->width, job->height,
                                    job->stride_y, job->stride_uv, job->rgba, job->front_rgba);
        else
            render_cached_nv12(job->table, job->y, job->uv, job->width, job->height,
                               job->stride_y, job->stride_uv, job->rgba, job->rgba_stride);
    } else {
        pthread_mutex_lock(&preview->render_lock);
        preview->render_job = *job;
        preview->render_active = CACHED_RENDER_WORKERS;
        ++preview->render_generation;
        pthread_cond_broadcast(&preview->render_cond);
        while (preview->render_active != 0) (void)pthread_cond_wait(&preview->render_cond, &preview->render_lock);
        if (job->sparse_lut != NULL) {
            for (unsigned i = 0; i < CACHED_RENDER_WORKERS; ++i) misses += preview->worker_misses[i];
        }
        pthread_mutex_unlock(&preview->render_lock);
    }
    pthread_mutex_unlock(&preview->render_submit_lock);
    return misses;
}

static int prepare_sparse(A5Preview *preview, const CacheKey *key)
{
    int result = 0;
    pthread_mutex_lock(&preview->cache_lock);
    if (preview->cache_enabled == 4) {
        if (preview->sparse_uv_pages == NULL)
            preview->sparse_uv_pages = calloc(CACHED_RENDER_WORKERS * SPARSE_UV_PAGES,
                                              sizeof(*preview->sparse_uv_pages));
        if (preview->sparse_uv_pages == NULL) goto done;
    } else {
        if (preview->sparse_entries == NULL)
            preview->sparse_entries = calloc(CACHED_RENDER_WORKERS * SPARSE_ENTRIES,
                                             sizeof(*preview->sparse_entries));
        if (preview->sparse_entries == NULL) goto done;
    }
    if (preview->sparse_key.path == NULL || !cache_key_equal(&preview->sparse_key, key)) {
        cache_key_free(&preview->sparse_key);
        if (cache_key_copy(&preview->sparse_key, key) != 0) goto done;
        preview->sparse_stamp += UINT32_C(1) << 24;
        if (preview->sparse_stamp == 0) {
            if (preview->sparse_uv_pages != NULL) {
                for (size_t page = 0; page < CACHED_RENDER_WORKERS * SPARSE_UV_PAGES; ++page)
                    preview->sparse_uv_pages[page].key = 0;
            } else {
                memset(preview->sparse_entries, 0,
                       CACHED_RENDER_WORKERS * SPARSE_ENTRIES * sizeof(*preview->sparse_entries));
            }
            preview->sparse_stamp = UINT32_C(1) << 24;
        }
        preview->sparse_bad_frames = 0;
        if (preview->cache_enabled == 3) preview->sparse_dense = 0;
    }
    result = !preview->sparse_dense;
done:
    pthread_mutex_unlock(&preview->cache_lock);
    return result;
}

static int sparse_ready(const A5Preview *preview)
{
    return (preview->cache_enabled == 2 || preview->cache_enabled == 4) && !preview->sparse_dense &&
           (preview->sparse_entries != NULL || preview->sparse_uv_pages != NULL) &&
           preview->sparse_key.path != NULL;
}

static void finish_sparse_frame(A5Preview *preview, uint64_t pixels, uint64_t misses, int paired)
{
    pthread_mutex_lock(&preview->cache_lock);
    ++preview->sparse_stats.frames;
    preview->sparse_stats.pixel_hits += pixels - misses;
    preview->sparse_stats.pixel_misses += misses;
    if (preview->cache_enabled != 3) {
        if (misses == pixels) ++preview->cache_stats.misses;
        else ++preview->cache_stats.hits;
    }
    if (paired) {
        ++preview->cache_stats.pair_prepared;
        ++preview->cache_stats.pair_reused;
    }
    if (pixels < SPARSE_MIN_PIXELS || 2u * misses <= pixels) preview->sparse_bad_frames = 0;
    else if (++preview->sparse_bad_frames == SPARSE_BAD_FRAMES) {
        /* Sticky until the next opt-in in modes 2 and 4. In mode 3 the dense build
         * is already pending, and a different key may retry sparse. */
        preview->sparse_dense = 1;
        ++preview->sparse_stats.dense_fallbacks;
    }
    pthread_mutex_unlock(&preview->cache_lock);
}

A5Preview *a5_preview_create(char *errbuf, size_t errlen)
{
    A5Preview *preview = calloc(1, sizeof(*preview));
    if (preview == NULL) message(errbuf, errlen, "out of memory");
    else {
        (void)pthread_mutex_init(&preview->cache_lock, NULL);
        (void)pthread_cond_init(&preview->cache_cond, NULL);
        (void)pthread_mutex_init(&preview->render_lock, NULL);
        (void)pthread_mutex_init(&preview->render_submit_lock, NULL);
        (void)pthread_cond_init(&preview->render_cond, NULL);
        if (errbuf != NULL && errlen != 0) errbuf[0] = '\0';
    }
    return preview;
}

int a5_preview_cache_enable(A5Preview *preview, int enabled)
{
    CacheTable *old = NULL;
    if (preview == NULL || enabled < 0 || enabled > 5) return A5_PREVIEW_GENERIC_ERROR;
    /* The pool is a cache-hit optimization only.  A failed optional worker
     * creation deliberately leaves exact cache rendering available on the
     * caller thread instead of changing the public cache-enable contract. */
    if (enabled && enabled != 5) (void)cached_render_pool_start(preview);
    pthread_mutex_lock(&preview->cache_lock);
    if (enabled && !preview->cache_thread_started) {
        if (pthread_create(&preview->cache_thread, NULL, cache_builder, preview) != 0) {
            preview->cache_enabled = 0; pthread_mutex_unlock(&preview->cache_lock); return A5_PREVIEW_GENERIC_ERROR;
        }
        preview->cache_thread_started = 1;
    }
    if (preview->cache_enabled != enabled) {
        ++preview->cache_request_id;
        cache_job_free(preview->cache_pending);
        preview->cache_pending = NULL;
        cache_key_free(&preview->cache_requested_key);
        preview->cache_requested_valid = 0;
        cache_key_free(&preview->sparse_key);
        free(preview->sparse_entries);
        preview->sparse_entries = NULL;
        free(preview->sparse_uv_pages);
        preview->sparse_uv_pages = NULL;
        preview->sparse_stamp = 0;
        preview->sparse_bad_frames = 0;
        preview->sparse_dense = 0;
        old = preview->cache_active;
        preview->cache_active = NULL;
        preview->cache_stats.ready = 0;
        preview->cache_stats.bytes = 0;
        if (old != NULL && --old->refs != 0) old = NULL;
    }
    preview->cache_enabled = enabled;
    pthread_cond_broadcast(&preview->cache_cond);
    pthread_mutex_unlock(&preview->cache_lock);
    cache_table_free(old);
    return 0;
}

int a5_preview_cache_wait_ready(A5Preview *preview, unsigned timeout_ms)
{
    uint64_t deadline;
    if (preview == NULL) return A5_PREVIEW_GENERIC_ERROR;
    deadline = monotonic_ms() + timeout_ms;
    for (;;) {
        int ready;
        pthread_mutex_lock(&preview->cache_lock);
        ready = sparse_ready(preview) ||
                (preview->cache_active != NULL && preview->cache_requested_valid &&
                 cache_key_equal(&preview->cache_active->key, &preview->cache_requested_key));
        pthread_mutex_unlock(&preview->cache_lock);
        if (ready) return 0;
        if (monotonic_ms() >= deadline) return A5_PREVIEW_GENERIC_ERROR;
        { struct timespec nap = {0, 1000000}; (void)nanosleep(&nap, NULL); }
    }
}

int a5_preview_cache_stats(A5Preview *preview, A5PreviewCacheStats *out)
{
    if (preview == NULL || out == NULL) return A5_PREVIEW_GENERIC_ERROR;
    pthread_mutex_lock(&preview->cache_lock);
    *out = preview->cache_stats;
    out->ready = sparse_ready(preview) ||
                 (preview->cache_active != NULL && preview->cache_requested_valid &&
                  cache_key_equal(&preview->cache_active->key, &preview->cache_requested_key));
    if (preview->sparse_entries != NULL)
        out->bytes += CACHED_RENDER_WORKERS * SPARSE_ENTRIES * sizeof(*preview->sparse_entries);
    if (preview->sparse_uv_pages != NULL)
        out->bytes += CACHED_RENDER_WORKERS * SPARSE_UV_PAGES * sizeof(*preview->sparse_uv_pages);
    pthread_mutex_unlock(&preview->cache_lock);
    return 0;
}

int a5_preview_sparse_stats(A5Preview *preview, A5PreviewSparseStats *out)
{
    if (preview == NULL || out == NULL) return A5_PREVIEW_GENERIC_ERROR;
    pthread_mutex_lock(&preview->cache_lock);
    *out = preview->sparse_stats;
    pthread_mutex_unlock(&preview->cache_lock);
    return 0;
}

static int ranges_overlap(const void *a, size_t an, const void *b, size_t bn)
{
    uintptr_t ap = (uintptr_t)a, bp = (uintptr_t)b;
    return ap < bp + bn && bp < ap + an;
}

static void horizontal_copy_rgba(const uint8_t *rear, uint8_t *front,
                                 unsigned width, unsigned height)
{
    for (unsigned row = 0; row < height; ++row)
        for (unsigned col = 0; col < width; ++col)
            memcpy(front + ((size_t)row * width + col) * 4u,
                   rear + ((size_t)row * width + width - 1u - col) * 4u, 4u);
}

static int render_nv12(A5Preview *preview, const uint8_t *y, const uint8_t *uv,
                       unsigned width, unsigned height, unsigned stride_y,
                       unsigned stride_uv, const char *path, int strength,
                       int matrix, int limited, uint8_t *rgba, size_t rgba_bytes, size_t rgba_stride,
                       uint8_t *front_rgba, size_t front_bytes,
                       char *errbuf, size_t errlen)
{
    pthread_t threads[PREVIEW_WORKERS];
    RenderJob jobs[PREVIEW_WORKERS];
    unsigned worker_count;
    unsigned created = 0;
    CacheTable *cache_table = NULL;
    const A5Lut identity = {0};
    const A5Lut *lut = &identity;

    if (errbuf != NULL && errlen != 0) errbuf[0] = '\0';
    if (preview == NULL || y == NULL || uv == NULL || rgba == NULL || width == 0 || height == 0 ||
        (width & 1u) != 0 || (height & 1u) != 0 || width > 2048 || height > 2048 ||
        stride_y < width || stride_uv < width || strength < 0 || strength > 100 ||
        (matrix != 601 && matrix != 709) || (limited != 0 && limited != 1) ||
        rgba_stride < (size_t)width * 4u || rgba_stride > SIZE_MAX / height ||
        rgba_bytes < rgba_stride * (height - 1u) + (size_t)width * 4u ||
        (front_rgba != NULL &&
         (front_bytes < (size_t)width * height * 4u ||
          ranges_overlap(rgba, (size_t)width * height * 4u, front_rgba,
                         (size_t)width * height * 4u) ||
          ranges_overlap(rgba, (size_t)width * height * 4u, y,
                         (size_t)(height - 1u) * stride_y + width) ||
          ranges_overlap(rgba, (size_t)width * height * 4u, uv,
                         (size_t)(height / 2u - 1u) * stride_uv + width) ||
          ranges_overlap(front_rgba, (size_t)width * height * 4u, y,
                         (size_t)(height - 1u) * stride_y + width) ||
          ranges_overlap(front_rgba, (size_t)width * height * 4u, uv,
                         (size_t)(height / 2u - 1u) * stride_uv + width)))) {
        message(errbuf, errlen, "invalid NV12 render arguments");
        return A5_PREVIEW_GENERIC_ERROR;
    }
    if (strength != 0) {
        if (path == NULL) {
            message(errbuf, errlen, "A5LT path missing");
            return A5_PREVIEW_RESOURCE_ERROR;
        }
        {
            int load_result = load_lut(preview, path, errbuf, errlen);
            if (load_result != 0) return load_result;
        }
        lut = &preview->lut;
    }
    CachedRenderJob job = {.y = y, .uv = uv, .rgba = rgba, .front_rgba = front_rgba,
                           .width = width, .height = height, .stride_y = stride_y,
                           .stride_uv = stride_uv, .rgba_stride = rgba_stride};
    if (preview->cache_enabled == 3)
        cache_table = cache_lease_or_request(preview, strength == 0 ? NULL : path,
                                             strength, matrix, limited);
    if (((preview->cache_enabled == 2 || preview->cache_enabled == 4) && !preview->sparse_dense) ||
        (preview->cache_enabled == 3 && cache_table == NULL)) {
        CacheKey key = {(char *)(strength == 0 ? "" : path),
                        strength == 0 ? 0 : (int64_t)preview->size,
                        strength == 0 ? 0 : (int64_t)preview->mtime_sec,
                        strength == 0 ? 0 : preview->mtime_nsec,
                        strength, matrix, limited};
        if (prepare_sparse(preview, &key)) {
            job.sparse_lut = lut;
            job.strength = (float)strength / 100.0f;
            job.matrix = matrix;
            job.limited = limited;
            job.sparse_stamp = preview->sparse_stamp;
            job.sparse_uv = preview->cache_enabled == 4;
            uint64_t misses = render_pooled(preview, &job);
            finish_sparse_frame(preview, (uint64_t)width * height, misses, front_rgba != NULL);
            return 0;
        }
    }
    if (preview->cache_enabled != 3)
        cache_table = cache_lease_or_request(preview, strength == 0 ? NULL : path,
                                             strength, matrix, limited);
    if (cache_table != NULL) {
        job.table = cache_table;
        if (preview->cache_enabled != 5) (void)render_pooled(preview, &job);
        else if (front_rgba != NULL)
            render_cached_nv12_pair(cache_table, y, uv, width, height, stride_y, stride_uv,
                                    rgba, front_rgba);
        else
            render_cached_nv12(cache_table, y, uv, width, height, stride_y, stride_uv,
                               rgba, rgba_stride);
        cache_release(preview, cache_table);
        if (front_rgba != NULL) {
            pthread_mutex_lock(&preview->cache_lock);
            ++preview->cache_stats.pair_prepared;
            ++preview->cache_stats.pair_reused;
            pthread_mutex_unlock(&preview->cache_lock);
        }
        return 0;
    }
    worker_count = height < PREVIEW_WORKERS ? height : PREVIEW_WORKERS;
    for (unsigned worker = 0; worker < worker_count; ++worker) {
        jobs[worker] = (RenderJob){
            y, uv, rgba, width, height * worker / worker_count,
            height * (worker + 1u) / worker_count, stride_y, stride_uv, rgba_stride, lut,
            (float)strength / 100.0f, matrix, limited
        };
        if (pthread_create(&threads[worker], NULL, render_rows, &jobs[worker]) != 0) {
            message(errbuf, errlen, "pthread_create failed");
            for (unsigned index = 0; index < created; ++index) (void)pthread_join(threads[index], NULL);
            return A5_PREVIEW_GENERIC_ERROR;
        }
        ++created;
    }
    for (unsigned worker = 0; worker < created; ++worker) (void)pthread_join(threads[worker], NULL);
    if (front_rgba != NULL) {
        horizontal_copy_rgba(rgba, front_rgba, width, height);
        pthread_mutex_lock(&preview->cache_lock);
        ++preview->cache_stats.pair_prepared;
        ++preview->cache_stats.pair_fallback;
        pthread_mutex_unlock(&preview->cache_lock);
    }
    return 0;
}

int a5_preview_render_nv12(A5Preview *preview, const uint8_t *y, const uint8_t *uv,
                           unsigned width, unsigned height, unsigned stride_y,
                           unsigned stride_uv, const char *path, int strength,
                           int matrix, int limited, uint8_t *rgba, size_t rgba_bytes,
                           char *errbuf, size_t errlen)
{
    return render_nv12(preview, y, uv, width, height, stride_y, stride_uv, path,
                       strength, matrix, limited, rgba, rgba_bytes, (size_t)width * 4u, NULL, 0,
                       errbuf, errlen);
}

int a5_preview_render_nv12_strided(A5Preview *preview, const uint8_t *y, const uint8_t *uv,
                                   unsigned width, unsigned height, unsigned stride_y,
                                   unsigned stride_uv, const char *path, int strength,
                                   int matrix, int limited, uint8_t *rgba, size_t rgba_bytes,
                                   size_t rgba_stride, char *errbuf, size_t errlen)
{
    return render_nv12(preview, y, uv, width, height, stride_y, stride_uv, path,
                       strength, matrix, limited, rgba, rgba_bytes, rgba_stride, NULL, 0,
                       errbuf, errlen);
}

int a5_preview_render_nv12_pair(A5Preview *preview, const uint8_t *y, const uint8_t *uv,
                                unsigned width, unsigned height, unsigned stride_y,
                                unsigned stride_uv, const char *path, int strength,
                                int matrix, int limited, uint8_t *rear_rgba,
                                size_t rear_bytes, uint8_t *front_rgba,
                                size_t front_bytes, char *errbuf, size_t errlen)
{
    if (front_rgba == NULL) {
        if (errbuf != NULL && errlen != 0) message(errbuf, errlen, "front RGBA missing");
        return A5_PREVIEW_GENERIC_ERROR;
    }
    return render_nv12(preview, y, uv, width, height, stride_y, stride_uv, path,
                       strength, matrix, limited, rear_rgba, rear_bytes, (size_t)width * 4u, front_rgba,
                       front_bytes, errbuf, errlen);
}

void a5_preview_destroy(A5Preview *preview)
{
    if (preview == NULL) return;
    pthread_mutex_lock(&preview->render_lock);
    preview->render_pool_stopping = 1;
    pthread_cond_broadcast(&preview->render_cond);
    pthread_mutex_unlock(&preview->render_lock);
    for (unsigned index = 0; index < preview->render_threads_started; ++index)
        (void)pthread_join(preview->render_threads[index], NULL);
    pthread_mutex_lock(&preview->cache_lock);
    preview->cache_stopping = 1;
    ++preview->cache_request_id;
    pthread_cond_broadcast(&preview->cache_cond);
    pthread_mutex_unlock(&preview->cache_lock);
    if (preview->cache_thread_started) (void)pthread_join(preview->cache_thread, NULL);
    cache_job_free(preview->cache_pending);
    cache_key_free(&preview->cache_requested_key);
    cache_key_free(&preview->sparse_key);
    free(preview->sparse_entries);
    free(preview->sparse_uv_pages);
    if (preview->cache_active != NULL) {
        /* Caller serialization is part of the baseline contract, therefore
         * no frame lease can outlive destroy. */
        preview->cache_active->refs = 0;
        cache_table_free(preview->cache_active);
    }
    (void)pthread_cond_destroy(&preview->render_cond);
    (void)pthread_mutex_destroy(&preview->render_submit_lock);
    (void)pthread_mutex_destroy(&preview->render_lock);
    (void)pthread_cond_destroy(&preview->cache_cond);
    (void)pthread_mutex_destroy(&preview->cache_lock);
    free_lut(&preview->lut);
    free(preview->path);
    free(preview);
}
