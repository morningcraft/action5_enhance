#ifndef A5_ADAPTERS_H
#define A5_ADAPTERS_H

/*
 * Foundation-owned camera adapter boundary, ABI 1.
 *
 * These types are deliberately distinct from the capability ABI: callers pass
 * only a display copy or a standalone JPEG and always retain the stock path.
 * Sessions are opened on the control plane, never from a frame callback.
 */
#include "a5_foundation_slots.h"

#ifdef __cplusplus
extern "C" {
#endif

#define A5_ADAPTER_ABI 1u

enum {
    A5_ADAPTER_ROLE_DISPLAY_COPY = 1u,
    A5_ADAPTER_ROLE_RECORDER = 2u,
    A5_ADAPTER_ROLE_PHOTO = 3u,
    A5_ADAPTER_ROLE_PHOTO_RETURN = 4u,
};

enum {
    A5_ADAPTER_STATE_INACTIVE = 0u,
    A5_ADAPTER_STATE_LIVE = 1u,
    A5_ADAPTER_STATE_SHUTTING_DOWN = 2u,
};

enum {
    A5_ADAPTER_DISPLAY_REAR = 0u,
    A5_ADAPTER_DISPLAY_FRONT = 1u,
};

enum {
    A5_ADAPTER_JPEG_STANDALONE_JPEG = 1u,
    A5_ADAPTER_JPEG_DJI_PACKET = 2u,
};

typedef struct {
    uint32_t abi;
    uint32_t role;
    uint32_t display;
    uint32_t state;
    uint32_t width;
    uint32_t height;
    uint32_t pixel_format;
    const uint8_t *data;
    size_t size;
    size_t row_stride;
} A5AdapterFrame;

typedef struct {
    uint32_t abi;
    uint32_t applied;
    const uint8_t *data;
    size_t size;
    int32_t status;
} A5AdapterResult;

typedef struct {
    uint32_t abi;
    uint32_t role;
    uint32_t state;
    uint32_t width;
    uint32_t height;
    uint32_t container;
    const uint8_t *data;
    size_t size;
    const char *metadata_json;
} A5AdapterJpeg;

/* Every return path initializes result to the original frame/JPEG.  Only a
 * successful Foundation response may select caller-owned scratch output. */
int a5_adapter_preview(A5FoundationSession *session, const A5AdapterFrame *frame,
                       uint8_t *scratch, size_t capacity, A5AdapterResult *result);
int a5_adapter_jpeg(A5FoundationSession *session, const A5AdapterJpeg *jpeg,
                    uint8_t *scratch, size_t capacity, A5AdapterResult *result);

/* `stock` is the already-computed stock rectangle.  `out` always receives it
 * when Foundation cannot provide a bounded replacement. */
int a5_adapter_geometry(A5FoundationSession *session, const A5GeometryRequest *request,
                        const A5GeometryResult *stock, A5GeometryResult *out);

#ifdef __cplusplus
}
#endif

#endif /* A5_ADAPTERS_H */
