#include "roi_copy.h"

int a5_nv12_center_2x_pipe(uint32_t width, uint32_t height,
                          const A5Plane original_planes[2], void *dst,
                          size_t dst_size) {
    if (!width || !height || (width & 7U) || (height & 7U))
        return 1;

    A5Nv12Window window = {
        .x = width / 4U,
        .y = height / 4U,
        .width = width / 2U,
        .height = height / 2U,
    };
    return a5_nv12_copy_window_pipe(width, height, original_planes, window,
                                   dst, dst_size);
}
