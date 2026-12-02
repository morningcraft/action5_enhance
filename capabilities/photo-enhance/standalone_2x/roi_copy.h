#ifndef A5_ROI_COPY_H
#define A5_ROI_COPY_H

#include <stddef.h>
#include <stdint.h>

#include "../yuv_photo_runtime/nv12_frame.h"

/*
 * Copies the central 2x NV12 crop from strided source planes to tightly
 * packed owned memory.  The source layout is validated in full before either
 * plane is read.  It never writes the source and does no scaling/conversion.
 *
 * original_planes contains the complete Y and UV mappings supplied by the
 * caller.  Cache handling and DMA mapping lifetime remain the caller's
 * responsibility.  dst_size must be (width / 2) * (height / 2) * 3 / 2.
 */
int a5_nv12_center_2x_pipe(uint32_t width, uint32_t height,
                            const A5Plane original_planes[2], void *dst,
                            size_t dst_size);

/* CPU-owned-memory coverage for the layout and pipe-copy contract. */
int a5_nv12_center_2x_pipe_selftest(void);

#endif
