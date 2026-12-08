#ifndef A5_PHOTO_GEOMETRY_H
#define A5_PHOTO_GEOMETRY_H

#include <stddef.h>
#include "../yuv_photo_runtime/nv12_frame.h"

typedef enum {
    A5_PHOTO_FULL,
    A5_PHOTO_2X,
    A5_PHOTO_SQUARE,
    A5_PHOTO_SCOPE,
    A5_PHOTO_L169_2X,
} A5PhotoCrop;

typedef enum {
    A5_PHOTO_LUT_UNSUPPORTED,
    A5_PHOTO_LUT_L43,
    A5_PHOTO_LUT_M43,
    A5_PHOTO_LUT_M169,
    A5_PHOTO_LUT_L169,
} A5PhotoLutFormat;

typedef struct {
    A5Nv12Window window;
    unsigned thumb_width, thumb_height, screen_width, screen_height;
} A5PhotoGeometry;

static inline A5PhotoGeometry a5_photo_geometry(A5PhotoCrop crop) {
    static const A5PhotoGeometry geometries[] = {
        [A5_PHOTO_FULL]    = {{0, 0, 7296, 5472}, 160, 120, 960, 720},
        [A5_PHOTO_2X]      = {{1824, 1368, 3648, 2736}, 160, 120, 960, 720},
        [A5_PHOTO_SQUARE]  = {{912, 0, 5472, 5472}, 160, 160, 720, 720},
        [A5_PHOTO_SCOPE]   = {{0, 1210, 7296, 3052}, 158, 66, 960, 402},
        [A5_PHOTO_L169_2X] = {{2000, 1128, 4000, 2256}, 160, 90, 1280, 720},
    };
    return (unsigned)crop < sizeof(geometries) / sizeof(geometries[0])
        ? geometries[crop] : (A5PhotoGeometry){0};
}

static inline int a5_photo_is_2x(A5PhotoCrop crop) {
    return crop == A5_PHOTO_2X || crop == A5_PHOTO_L169_2X;
}

/* Source frame that a crop was derived from.  The stock L 16:9 JPEG is
 * 8000x4512; its central 2x JPEG is 4000x2256 (same orientation tag). */
static inline void a5_photo_source_size(A5PhotoCrop crop, unsigned *width, unsigned *height) {
    if (crop == A5_PHOTO_L169_2X) { *width = 8000; *height = 4512; }
    else { *width = 7296; *height = 5472; }
}

/* Native JPEG main and companion sizes. Native stock modes keep the entire
 * frame and its EXIF/DCF geometry. L (4:3) and L (16:9) can pick a crop
 * above; the 16:9 crop preserves the stock orientation tag. */
static inline A5PhotoGeometry a5_photo_lut_geometry(A5PhotoLutFormat format) {
    static const A5PhotoGeometry formats[] = {
        [A5_PHOTO_LUT_M43]  = {{0, 0, 3648, 2736}, 160, 120, 960, 720},
        [A5_PHOTO_LUT_M169] = {{0, 0, 4000, 2256}, 160, 90, 1280, 720},
        [A5_PHOTO_LUT_L169] = {{0, 0, 8000, 4512}, 160, 90, 1280, 720},
    };
    if (format == A5_PHOTO_LUT_L43) return a5_photo_geometry(A5_PHOTO_FULL);
    return (unsigned)format < sizeof(formats) / sizeof(*formats)
        ? formats[format] : (A5PhotoGeometry){0};
}

static inline size_t a5_photo_nv12_bytes(A5PhotoGeometry geometry) {
    return (size_t)geometry.window.width * geometry.window.height * 3 / 2;
}

/* Round to the nearest even preview size, then align the center to NV12 UV. */
static inline A5Nv12Window a5_photo_preview_window(unsigned width,unsigned height,A5PhotoCrop crop) {
    if(crop!=A5_PHOTO_SQUARE&&crop!=A5_PHOTO_SCOPE)
        return (A5Nv12Window){0,0,width,height};
    A5Nv12Window source=a5_photo_geometry(crop).window;
    unsigned w=(unsigned)(((uint64_t)width*source.width+7296)/(2*7296))*2;
    unsigned h=(unsigned)(((uint64_t)height*source.height+5472)/(2*5472))*2;
    return (A5Nv12Window){((width-w)/2)&~1U,((height-h)/2)&~1U,w,h};
}

#endif
