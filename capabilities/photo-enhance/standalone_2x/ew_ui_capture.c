/*
 * A5 EmbeddedWizard GUI-only bitmap diagnostic.
 *
 * ABI evidence (10.00.16.13 dji_gui_on_disp0):
 * - _trial/dji_gui_on_disp0.cache.pkl: CoreRoot_Draw=0x693d10,
 *   OsmoGuiOsmoApp_Draw=0x95c4d0,
 *   GraphicsCanvas_{Init,AttachBitmap,DetachBitmap} are present.
 * - _trial/da.py 693d10: x0 Root, x1 Canvas, x2/x3 clip XRect,
 *   x4 offset XPoint, w5 opacity, w6 blend; it then enters CoreView draw.
 * - _trial/da.py 8a5750: GraphicsCanvas creates EwCreateBitmap(format=0),
 *   so 0 is this target's EW_PIXEL_FORMAT_NATIVE.
 *
 * Official contracts:
 * https://doc.embedded-wizard.de/ansic-gfx-ewlockbitmap?v=12.00
 * https://doc.embedded-wizard.de/ansic-gfx-xbitmaplock?v=12.00
 * In particular, never assume RGBA order or row contiguity: export the native
 * bytes together with Pixel1 pitch metadata.  A read lock can validly fail.
 */
#define _GNU_SOURCE
#include "ew_ui_capture.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct { uint64_t a, b; } A5Rect;
typedef struct {
    void *pixel1;
    int32_t pitch1x;
    int32_t pitch1y;
    void *pixel2;
    int32_t pitch2x;
    int32_t pitch2y;
} A5BitmapLock;

typedef void *(*A5NewObjectIndirect)(void *vmt, void *unused);
typedef void (*A5LockObject)(void *object);
typedef void (*A5UnlockObject)(void *object);
typedef void *(*A5CreateBitmap)(int format, uint64_t size, int32_t delay,
                                int32_t frames);
typedef A5BitmapLock *(*A5LockBitmap)(void *bitmap, int32_t frame,
                                      A5Rect area, uint8_t read, uint8_t write);
typedef void (*A5UnlockBitmap)(A5BitmapLock *lock);
typedef void (*A5FreeBitmap)(void *bitmap);
typedef void (*A5CanvasAttach)(void *canvas, void *bitmap);
typedef void (*A5CanvasDetach)(void *canvas);
typedef A5Rect (*A5GetBounds)(void *view);
typedef void (*A5RootDraw)(void *root, void *canvas, uint64_t clip1,
                           uint64_t clip2, uint64_t offset, uint8_t opacity,
                           uint8_t blend);

enum {
    A5_EW_CAPTURE_OK = 0,
    A5_EW_CAPTURE_EINVAL = -1,
    A5_EW_CAPTURE_EAPI = -2,
    A5_EW_CAPTURE_EBOUNDS = -3,
    A5_EW_CAPTURE_EALLOC = -4,
    A5_EW_CAPTURE_ELOCK = -5,
    A5_EW_CAPTURE_EIO = -6,
    A5_EW_CAPTURE_EDRAW = -7,
};

/* CoreRoot_Draw is hidden in this firmware's dynsym.  The caller gates this
 * module to the already hash-verified disp0 image; do not use on disp1/new FW.
 * The primary capture dispatches the live app VMT draw slot; generic CoreRoot
 * draw is emitted only as a comparison because it bypasses app composition. */
static const uintptr_t k_core_root_draw_rva = 0x693d10UL;
static const uintptr_t k_osmo_app_draw_rva = 0x95c4d0UL;

static int path_is_owned(const char *prefix) {
    const char *a = "/run/a5-2x/";
    const char *b = "/data/local/a5-2x/";
    size_t n;
    if (!prefix || !(n = strlen(prefix)) || n > 220 || strstr(prefix, "..")) return 0;
    return !strncmp(prefix, a, strlen(a)) || !strncmp(prefix, b, strlen(b));
}

static int nonnegative_span(int32_t end, int32_t begin, int32_t *out) {
    int64_t v = (int64_t)end - begin;
    if (v <= 0 || v > INT32_MAX) return 0;
    *out = (int32_t)v;
    return 1;
}

static int abs_pitch(int32_t pitch, size_t *out) {
    int64_t v = pitch;
    if (v < 0) v = -v;
    if (v <= 0 || v > 16) return 0; /* a pixel stride, not a row stride */
    *out = (size_t)v;
    return 1;
}

static int write_all(int fd, const void *buf, size_t count) {
    const uint8_t *p = buf;
    while (count) {
        ssize_t n = write(fd, p, count);
        if (n <= 0) return 0;
        p += (size_t)n;
        count -= (size_t)n;
    }
    return 1;
}

static int publish_file(const char *tmp, const char *final, const void *buf, size_t size) {
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    int ok = fd >= 0;
    if (ok) ok = write_all(fd, buf, size);
    if (ok) ok = fsync(fd) == 0;
    if (fd >= 0 && close(fd) != 0) ok = 0;
    if (!ok) {
        unlink(tmp);
        return 0;
    }
    return rename(tmp, final) == 0;
}

static int capture_one(void *root, const char *prefix, A5RootDraw root_draw,
                       const char *dispatch, uintptr_t draw_rva) {
    A5NewObjectIndirect new_object;
    A5LockObject lock_object;
    A5UnlockObject unlock_object;
    A5CreateBitmap create_bitmap;
    A5LockBitmap lock_bitmap;
    A5UnlockBitmap unlock_bitmap;
    A5FreeBitmap free_bitmap;
    A5CanvasAttach canvas_attach;
    A5CanvasDetach canvas_detach;
    A5GetBounds get_bounds;
    A5Rect bounds, area;
    void *canvas = NULL, *bitmap = NULL, *vmt;
    A5BitmapLock *lock = NULL;
    uint8_t *raw = NULL;
    int32_t width, height, x1, y1, x2, y2;
    size_t pixel_bytes, total, nonzero = 0;
    int result = A5_EW_CAPTURE_EAPI;
    char raw_path[PATH_MAX], raw_tmp[PATH_MAX], json_path[PATH_MAX], json_tmp[PATH_MAX];
    char json[640];

    if (!root || !path_is_owned(prefix)) return A5_EW_CAPTURE_EINVAL;
    new_object = (A5NewObjectIndirect)dlsym(RTLD_DEFAULT, "EwNewObjectIndirect");
    lock_object = (A5LockObject)dlsym(RTLD_DEFAULT, "EwLockObject");
    unlock_object = (A5UnlockObject)dlsym(RTLD_DEFAULT, "EwUnlockObject");
    create_bitmap = (A5CreateBitmap)dlsym(RTLD_DEFAULT, "EwCreateBitmap");
    lock_bitmap = (A5LockBitmap)dlsym(RTLD_DEFAULT, "EwLockBitmap");
    unlock_bitmap = (A5UnlockBitmap)dlsym(RTLD_DEFAULT, "EwUnlockBitmap");
    free_bitmap = (A5FreeBitmap)dlsym(RTLD_DEFAULT, "EwFreeBitmap");
    canvas_attach = (A5CanvasAttach)dlsym(RTLD_DEFAULT, "GraphicsCanvas_AttachBitmap");
    canvas_detach = (A5CanvasDetach)dlsym(RTLD_DEFAULT, "GraphicsCanvas_DetachBitmap");
    get_bounds = (A5GetBounds)dlsym(RTLD_DEFAULT, "CoreRectView_OnGetBounds");
    vmt = dlsym(RTLD_DEFAULT, "__vmt_GraphicsCanvas");
    if (!new_object || !lock_object || !unlock_object || !create_bitmap || !lock_bitmap ||
        !unlock_bitmap || !free_bitmap || !canvas_attach || !canvas_detach || !get_bounds ||
        !vmt || !root_draw || !dispatch) goto out;

    bounds = get_bounds(root);
    x1 = (int32_t)bounds.a; y1 = (int32_t)(bounds.a >> 32);
    x2 = (int32_t)bounds.b; y2 = (int32_t)(bounds.b >> 32);
    /* The isolated canvas has origin (0,0). Refuse an unknown translated Root
     * rather than silently export a shifted/partially clipped image. */
    if (x1 != 0 || y1 != 0 || !nonnegative_span(x2, x1, &width) ||
        !nonnegative_span(y2, y1, &height)) {
        result = A5_EW_CAPTURE_EBOUNDS;
        goto out;
    }
    area = bounds;
    canvas = new_object(vmt, NULL); /* managed object: protect across the draw */
    if (!canvas) { result = A5_EW_CAPTURE_EALLOC; goto out; }
    lock_object(canvas);
    lock_object(root);
    bitmap = create_bitmap(0 /* verified target Native */, ((uint64_t)(uint32_t)height << 32) |
                           (uint32_t)width, 0, 1);
    if (!bitmap) { result = A5_EW_CAPTURE_EALLOC; goto out; }
    canvas_attach(canvas, bitmap);
    /* Off-screen canvas only. No viewport attach, no Root Begin/End/Update. */
    root_draw(root, canvas, area.a, area.b, 0 /* offset */, 255, 0);
    lock = lock_bitmap(bitmap, 0, area, 1, 0);
    if (!lock || !lock->pixel1 || !abs_pitch(lock->pitch1x, &pixel_bytes)) {
        result = A5_EW_CAPTURE_ELOCK;
        goto out;
    }
    if ((size_t)width > SIZE_MAX / (size_t)height ||
        (size_t)width * (size_t)height > SIZE_MAX / pixel_bytes) {
        result = A5_EW_CAPTURE_EALLOC;
        goto out;
    }
    total = (size_t)width * (size_t)height * pixel_bytes;
    raw = malloc(total);
    if (!raw) { result = A5_EW_CAPTURE_EALLOC; goto out; }
    for (int32_t y = 0; y < height; ++y) for (int32_t x = 0; x < width; ++x) {
        const uint8_t *src = (const uint8_t *)lock->pixel1 +
            (ptrdiff_t)y * lock->pitch1y + (ptrdiff_t)x * lock->pitch1x;
        uint8_t *dst = raw + ((size_t)y * (size_t)width + (size_t)x) * pixel_bytes;
        memcpy(dst, src, pixel_bytes);
    }
    for (size_t i = 0; i < total; ++i) nonzero += raw[i] != 0;
    if (snprintf(raw_path, sizeof(raw_path), "%s.raw", prefix) >= (int)sizeof(raw_path) ||
        snprintf(raw_tmp, sizeof(raw_tmp), "%s.raw.tmp", prefix) >= (int)sizeof(raw_tmp) ||
        snprintf(json_path, sizeof(json_path), "%s.json", prefix) >= (int)sizeof(json_path) ||
        snprintf(json_tmp, sizeof(json_tmp), "%s.json.tmp", prefix) >= (int)sizeof(json_tmp)) {
        result = A5_EW_CAPTURE_EIO;
        goto out;
    }
    if (!publish_file(raw_tmp, raw_path, raw, total)) { result = A5_EW_CAPTURE_EIO; goto out; }
    int n = snprintf(json, sizeof(json),
        "{\"kind\":\"embeddedwizard-gui-only-raw\",\"draw_dispatch\":\"%s\",\"draw_rva\":\"0x%lx\",\"width\":%d,\"height\":%d,"
        "\"format\":\"EW_PIXEL_FORMAT_NATIVE(0)\",\"pitch1_x\":%d,\"pitch1_y\":%d,"
        "\"pitch2_x\":%d,\"pitch2_y\":%d,\"has_pixel2\":%s,\"raw_bytes\":%zu,"
        "\"nonzero_bytes\":%zu,\"read_lock\":true}\n", dispatch,(unsigned long)draw_rva,width,height,lock->pitch1x,
        lock->pitch1y, lock->pitch2x, lock->pitch2y, lock->pixel2 ? "true" : "false", total, nonzero);
    if (n < 0 || (size_t)n >= sizeof(json) || !publish_file(json_tmp, json_path, json, (size_t)n)) {
        unlink(raw_path);
        result = A5_EW_CAPTURE_EIO;
        goto out;
    }
    result = A5_EW_CAPTURE_OK;
out:
    if (lock) unlock_bitmap(lock);
    if (bitmap && canvas) canvas_detach(canvas);
    if (bitmap) free_bitmap(bitmap);
    if (canvas) unlock_object(canvas);
    /* Root is locked only after canvas allocation succeeds. */
    if (canvas) unlock_object(root);
    free(raw);
    return result;
}

int a5_ew_ui_capture(void *root, const char *prefix) {
    Dl_info info;
    void *anchor=dlsym(RTLD_DEFAULT,"CoreGroup_Add");
    void *app_vmt=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiOsmoApp");
    if(!root||!prefix||!anchor||!app_vmt||!dladdr(anchor,&info)||!info.dli_fbase)
        return A5_EW_CAPTURE_EAPI;
    uintptr_t base=(uintptr_t)info.dli_fbase;
    /* The GUI hook already hash-gates disp0.  This object-level gate prevents
     * dispatching an arbitrary object or firmware-specific VMT. */
    void **vmt=*(void ***)root;
    if(vmt!=app_vmt || (uintptr_t)vmt[0x68/8]!=base+k_osmo_app_draw_rva)
        return A5_EW_CAPTURE_EDRAW;
    int primary=capture_one(root,prefix,(A5RootDraw)vmt[0x68/8],"virtual-osmo-app",k_osmo_app_draw_rva);
    char generic[PATH_MAX];
    if(primary || snprintf(generic,sizeof(generic),"%s.generic",prefix)>=(int)sizeof(generic))
        return primary?primary:A5_EW_CAPTURE_EIO;
    return capture_one(root,generic,(A5RootDraw)(base+k_core_root_draw_rva),"generic-core-root",k_core_root_draw_rva);
}
