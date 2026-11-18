#ifndef A5_PREVIEW_PROCESSOR_H
#define A5_PREVIEW_PROCESSOR_H

#include <stddef.h>
#include <stdint.h>

/* CPU-only RGBA preview converter.  The context owns an A5LT cache; callers
 * serialize create/render/destroy and retain ownership of both NV12 planes. */
typedef struct A5Preview A5Preview;

typedef struct {
    int ready;
    uint64_t hits;
    uint64_t misses;
    uint64_t build_ms;
    uint64_t bytes;
    uint64_t cancel;
    uint64_t snapshot_count;
    uint64_t build_started;
    /* Dual-write accounting. prepared is a successful pair request, reused
     * means its pixels came directly from the ready lookup table, and fallback
     * is the exact legacy rear render followed by the horizontal front copy. */
    uint64_t pair_prepared;
    uint64_t pair_reused;
    uint64_t pair_fallback;
} A5PreviewCacheStats;

typedef struct {
    uint64_t pixel_hits;
    uint64_t pixel_misses;
    uint64_t frames;
    uint64_t dense_fallbacks;
} A5PreviewSparseStats;

/* Render failures are deliberately split for the hook: -2 means the requested
 * immutable A5LT resource was unavailable or invalid before any output work;
 * -1 remains an argument, allocation, or worker failure. */
enum {
    A5_PREVIEW_GENERIC_ERROR = -1,
    A5_PREVIEW_RESOURCE_ERROR = -2,
};

A5Preview *a5_preview_create(char *errbuf, size_t errlen);

/* Cache modes: 0 uncached, 1 dense 256^3 RGBA8 table, 2 bounded on-demand
 * memoization, 3 on-demand memoization while the dense table builds,
 * 4 bounded per-chroma pages with lazy luma entries, 5 dense lookup on the
 * caller thread. All modes use the same color calculation and rounding. */
int a5_preview_cache_enable(A5Preview *preview, int enabled);
/* Test/benchmark-only synchronization point. Never call on a frame path. */
int a5_preview_cache_wait_ready(A5Preview *preview, unsigned timeout_ms);
int a5_preview_cache_stats(A5Preview *preview, A5PreviewCacheStats *out);
int a5_preview_sparse_stats(A5Preview *preview, A5PreviewSparseStats *out);

/* Converts one linear NV12 frame to top-to-bottom RGBA8.  `y` and `uv` are
 * read-only planes with their respective pitches.  A zero strength needs no
 * LUT path and performs only the explicit YUV->RGB conversion. */
int a5_preview_render_nv12(A5Preview *preview, const uint8_t *y,
                           const uint8_t *uv, unsigned width, unsigned height,
                           unsigned stride_y, unsigned stride_uv,
                           const char *immutable_a5lt_path, int strength,
                           int matrix, int limited, uint8_t *rgba,
                           size_t rgba_bytes, char *errbuf, size_t errlen);

/* Same pixels as a5_preview_render_nv12, with an explicit destination pitch.
 * The destination must not alias the input planes. Padding is untouched. */
int a5_preview_render_nv12_strided(A5Preview *preview, const uint8_t *y,
                                   const uint8_t *uv, unsigned width, unsigned height,
                                   unsigned stride_y, unsigned stride_uv,
                                   const char *immutable_a5lt_path, int strength,
                                   int matrix, int limited, uint8_t *rgba,
                                   size_t rgba_bytes, size_t rgba_stride,
                                   char *errbuf, size_t errlen);

/* Exact rear/front variant for the photo LCD fanout.  Both RGBA destinations
 * are required, must have width*height*4 bytes, and must not overlap each
 * other or either input plane.  The rear result is byte-identical to the
 * legacy API; front is its horizontal mirror.  A ready cache writes both from
 * one lookup; an unavailable/cold cache retains the legacy rear renderer then
 * mirrors that result.  Invalid arguments write neither destination. */
int a5_preview_render_nv12_pair(A5Preview *preview, const uint8_t *y,
                                const uint8_t *uv, unsigned width,
                                unsigned height, unsigned stride_y,
                                unsigned stride_uv,
                                const char *immutable_a5lt_path, int strength,
                                int matrix, int limited, uint8_t *rear_rgba,
                                size_t rear_bytes, uint8_t *front_rgba,
                                size_t front_bytes, char *errbuf, size_t errlen);

void a5_preview_destroy(A5Preview *preview);

#endif
