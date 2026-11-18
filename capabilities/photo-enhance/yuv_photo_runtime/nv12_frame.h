#ifndef A5_NV12_FRAME_H
#define A5_NV12_FRAME_H
#include <stdint.h>
#include <stddef.h>
typedef struct {
    uintptr_t address;
    uint64_t bytes;
    uint32_t stride;
    uint32_t scanlines;
} A5Plane;
typedef struct {
    uint32_t x, y, width, height;
} A5Nv12Window;
/* Copies valid rows to owned tightly packed memory. No interpolation,
 * conversion or source writes. Invalid layouts fail before copying. */
int a5_nv12_copy(uint32_t w,uint32_t h,const A5Plane planes[2],void *dst,size_t size);
/* Linux write/read copy through a bounded pipe. Unlike readv page pinning,
 * copy_from_user supports the device's verified PFN/IO DMA mappings. */
int a5_nv12_copy_pipe(uint32_t w,uint32_t h,const A5Plane planes[2],void *dst,size_t size);
/* Copies a chroma-aligned window from complete source plane mappings. */
int a5_nv12_copy_window_pipe(uint32_t source_width, uint32_t source_height,
                            const A5Plane planes[2], A5Nv12Window window,
                            void *dst, size_t size);
int a5_nv12_copy_selftest(void);
/* Tightly packed OWNED CPU memory only. The main image is copied 1:1. */
int a5_nv12_center_2x(const void *src,size_t src_size,uint32_t w,uint32_t h,void *dst,size_t dst_size);
int a5_nv12_center_2x_file(const char *src,const char *dst,int w,int h);
#endif
