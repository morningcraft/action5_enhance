#ifndef A5_CAPABILITY_H
#define A5_CAPABILITY_H

/*
 * Action 5 native capability SDK, ABI 1.
 *
 * A capability package is loaded by Foundation; it exposes only the slots it
 * declares in its manifest. It is not a general LD_PRELOAD or symbol-hook ABI.
 *
 * Rules for implementations:
 *   - return 0 on success; use the A5_E* codes below on failure;
 *   - never write a source buffer or the filesystem;
 *   - never block on UI, Binder, network or sleep;
 *   - return a bounded error string, never a pointer to transient memory;
 *   - a missing/old slot function is treated as "not implemented" and the
 *     stock path continues.
 *
 * The ABI is append-only. A struct's `abi` field must equal A5_CAPABILITY_ABI;
 * future versions may add fields only after existing members.
 */

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define A5_CAPABILITY_API "a5-capability-sdk/v1"
#define A5_CAPABILITY_ABI 1u

/* Slot bitmap (also used in the package manifest). */
#define A5_SLOT_JPEG_RETURN    (1u << 0)
#define A5_SLOT_PREVIEW_FRAME  (1u << 1)
#define A5_SLOT_GUI_PAGE       (1u << 2)
#define A5_SLOT_DEVICE_COMMAND (1u << 3)
#define A5_SLOT_PHOTO_GEOMETRY (1u << 4)

#define A5_SLOT_ALL (A5_SLOT_JPEG_RETURN | A5_SLOT_PREVIEW_FRAME | \
                     A5_SLOT_GUI_PAGE | A5_SLOT_DEVICE_COMMAND | \
                     A5_SLOT_PHOTO_GEOMETRY)

/* Status codes. Positive values are reserved for package-defined warnings. */
#define A5_OK         0
#define A5_EINVAL    -1
#define A5_EBUSY     -2
#define A5_ESIZE     -3
#define A5_ENOSYS    -4
#define A5_ETIMEOUT  -5
#define A5_EINTERNAL -6

/* Pixel formats for preview requests. */
#define A5_PIXEL_NV12 1u
#define A5_PIXEL_RGBA 2u

/* Geometry modes. */
#define A5_CROP_FULL   0u
#define A5_CROP_CENTER_2X 1u
#define A5_CROP_SQUARE 2u
#define A5_CROP_SCOPE  3u

typedef struct {
    uint32_t abi;              /* A5_CAPABILITY_ABI */
    uint32_t slots;            /* A5_SLOT_* bitmap implemented by this library */
    const char *id;            /* package id, must match the manifest */
    const char *version;       /* package version */
} A5CapabilityInfo;

/*
 * JPEG return slot.
 *
 * `data/size` is the stock JPEG and is read-only. If the implementation wants
 * to replace it, it writes a complete JPEG to `out` and sets `out_size`.
 * `out_size == 0` means "use the stock JPEG". `out` may be NULL when
 * `out_capacity == 0` (query/cancel path).
 */
typedef struct {
    uint32_t abi;
    uint32_t width;
    uint32_t height;
    const uint8_t *data;
    size_t size;
    const char *metadata_json; /* read-only; may be NULL */
    uint8_t *out;
    size_t out_capacity;
    size_t out_size;
} A5JpegRequest;

/*
 * Preview-frame slot. `data` is the display copy only; implementations must
 * not modify it. `out/out_size` follows the same convention as JPEG.
 */
typedef struct {
    uint32_t abi;
    uint32_t width;
    uint32_t height;
    uint32_t pixel_format;     /* A5_PIXEL_* */
    const uint8_t *data;
    size_t size;
    uint8_t *out;
    size_t out_capacity;
    size_t out_size;
} A5PreviewRequest;

/* GUI registration context. Foundation owns the object; the slot must not
 * keep pointers to it after return. */
typedef struct {
    uint32_t abi;
    const char *package_id;
    void *user;                /* Foundation-owned; opaque to the slot */
} A5GuiContext;

/* Photo geometry slot. The request is read-only; result must be a rectangle
 * inside the source frame. No sensor or stream configuration is allowed. */
typedef struct {
    uint32_t abi;
    uint32_t mode;             /* A5_CROP_* */
    uint32_t width;
    uint32_t height;
} A5GeometryRequest;

typedef struct {
    uint32_t abi;
    uint32_t x;
    uint32_t y;
    uint32_t width;
    uint32_t height;
} A5GeometryResult;

/*
 * Required export: Foundation calls this before any slot. Returning NULL, a
 * mismatched ABI, an id/version mismatch, or a slot not declared in the
 * manifest makes the package load fail closed.
 */
const A5CapabilityInfo *a5_capability_info(void);

/* Optional slot exports. A package must export exactly the slots it declares;
 * unimplemented slots remain absent (or return A5_ENOSYS). */
int a5_slot_jpeg_return(const A5JpegRequest *request,
                        char *error, size_t error_size);
int a5_slot_preview_frame(const A5PreviewRequest *request,
                          char *error, size_t error_size);
int a5_slot_gui_register(const A5GuiContext *context,
                         char *error, size_t error_size);
int a5_slot_device_command(const char *name, const char *input_json,
                           char *output_json, size_t output_size,
                           char *error, size_t error_size);
int a5_slot_photo_geometry(const A5GeometryRequest *request,
                           A5GeometryResult *result,
                           char *error, size_t error_size);

#ifdef __cplusplus
}
#endif

#endif /* A5_CAPABILITY_H */
