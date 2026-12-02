#ifndef A5_AB24_BUFFER_H
#define A5_AB24_BUFFER_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    void *buffer;
    uint8_t *data;
    size_t size;
    size_t stride;
    void *lease;
} A5Ab24Output;

typedef struct {
    uint64_t allocated;
    uint64_t reused;
    uint64_t live;
    uint64_t held;
} A5Ab24PoolStats;

/* Render into data using stride, then finish before submitting the buffer.
 * The caller owns one buffer reference and supplies RGBA GstVideoMeta. */
int a5_ab24_output_begin(unsigned width, unsigned height, A5Ab24Output *output);
int a5_ab24_output_finish(A5Ab24Output *output);

/* End any open write and release the caller's buffer reference. Consumers
 * can retain the backing BO through the GstMemory attached to the buffer. */
void a5_ab24_output_discard(A5Ab24Output *output);
void a5_ab24_output_pool_stats(A5Ab24PoolStats *stats);
/* Drop idle pool references only; downstream holders remain valid. */
void a5_ab24_output_pool_trim(void);

#endif
