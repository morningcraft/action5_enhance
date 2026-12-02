#include "a5_adapters.h"

#include <limits.h>
#include <stdint.h>

static int ranges_overlap(const void *left, size_t left_size,
                          const void *right, size_t right_size)
{
    uintptr_t a = (uintptr_t)left, b = (uintptr_t)right;
    if (left_size > UINTPTR_MAX - a || right_size > UINTPTR_MAX - b) {
        return 1;
    }
    return a < b + right_size && b < a + left_size;
}

static void fallback(A5AdapterResult *result, const uint8_t *data, size_t size, int status)
{
    if (result == NULL) {
        return;
    }
    result->abi = A5_ADAPTER_ABI;
    result->applied = 0;
    result->data = data;
    result->size = size;
    result->status = status;
}

static int preview_layout(const A5AdapterFrame *frame, size_t *expected)
{
    size_t pixels;
    if (frame == NULL || frame->abi != A5_ADAPTER_ABI || frame->data == NULL ||
        frame->width == 0 || frame->height == 0) {
        return A5_EINVAL;
    }
    if (frame->width > SIZE_MAX / frame->height) {
        return A5_ESIZE;
    }
    pixels = (size_t)frame->width * frame->height;
    if (frame->pixel_format == A5_PIXEL_RGBA) {
        if (pixels > SIZE_MAX / 4u) {
            return A5_ESIZE;
        }
        *expected = pixels * 4u;
        if (frame->row_stride != (size_t)frame->width * 4u) {
            return A5_EINVAL;
        }
    } else if (frame->pixel_format == A5_PIXEL_NV12) {
        if ((frame->width & 1u) != 0 || (frame->height & 1u) != 0 ||
            pixels > SIZE_MAX / 3u || pixels * 3u > SIZE_MAX / 2u) {
            return A5_EINVAL;
        }
        *expected = pixels * 3u / 2u;
        if (frame->row_stride != frame->width) {
            return A5_EINVAL;
        }
    } else {
        return A5_EINVAL;
    }
    return frame->size == *expected ? A5_OK : A5_ESIZE;
}

int a5_adapter_preview(A5FoundationSession *session, const A5AdapterFrame *frame,
                       uint8_t *scratch, size_t capacity, A5AdapterResult *result)
{
    size_t expected = 0;
    int status;
    fallback(result, frame ? frame->data : NULL, frame ? frame->size : 0, A5_EINVAL);
    if (result == NULL || frame == NULL || frame->abi != A5_ADAPTER_ABI ||
        frame->role != A5_ADAPTER_ROLE_DISPLAY_COPY ||
        frame->state != A5_ADAPTER_STATE_LIVE ||
        (frame->display != A5_ADAPTER_DISPLAY_REAR &&
         frame->display != A5_ADAPTER_DISPLAY_FRONT)) {
        return A5_EINVAL;
    }
    status = preview_layout(frame, &expected);
    if (status != A5_OK || scratch == NULL || capacity < expected ||
        ranges_overlap(frame->data, frame->size, scratch, capacity)) {
        status = status == A5_OK ? A5_EINVAL : status;
        fallback(result, frame->data, frame->size, status);
        return status;
    }
    A5PreviewRequest request = {
        .abi = A5_CAPABILITY_ABI, .width = frame->width, .height = frame->height,
        .pixel_format = frame->pixel_format, .data = frame->data, .size = frame->size,
        .out = scratch, .out_capacity = capacity, .out_size = 0,
    };
    status = a5_foundation_preview(session, &request);
    /* A display copy must retain its validated tight layout and byte count. */
    if (status == A5_OK && request.out_size == expected) {
        result->abi = A5_ADAPTER_ABI;
        result->applied = 1;
        result->data = scratch;
        result->size = request.out_size;
        result->status = A5_OK;
        return A5_OK;
    }
    if (status == A5_OK && request.out_size == 0) {
        fallback(result, frame->data, frame->size, A5_OK);
        return A5_OK;
    }
    if (status == A5_OK) {
        status = A5_EINTERNAL;
    }
    fallback(result, frame->data, frame->size, status);
    return status;
}

int a5_adapter_jpeg(A5FoundationSession *session, const A5AdapterJpeg *jpeg,
                    uint8_t *scratch, size_t capacity, A5AdapterResult *result)
{
    int status;
    fallback(result, jpeg ? jpeg->data : NULL, jpeg ? jpeg->size : 0, A5_EINVAL);
    if (result == NULL || jpeg == NULL || jpeg->abi != A5_ADAPTER_ABI ||
        jpeg->role != A5_ADAPTER_ROLE_PHOTO_RETURN || jpeg->state != A5_ADAPTER_STATE_LIVE ||
        jpeg->container != A5_ADAPTER_JPEG_STANDALONE_JPEG || jpeg->data == NULL ||
        jpeg->width == 0 || jpeg->height == 0 || jpeg->size == 0 || scratch == NULL ||
        capacity < jpeg->size || ranges_overlap(jpeg->data, jpeg->size, scratch, capacity)) {
        return A5_EINVAL;
    }
    A5JpegRequest request = {
        .abi = A5_CAPABILITY_ABI, .width = jpeg->width, .height = jpeg->height,
        .data = jpeg->data, .size = jpeg->size, .metadata_json = jpeg->metadata_json,
        .out = scratch, .out_capacity = capacity, .out_size = 0,
    };
    status = a5_foundation_jpeg(session, &request);
    if (status == A5_OK && request.out_size != 0 && request.out_size <= capacity) {
        result->abi = A5_ADAPTER_ABI;
        result->applied = 1;
        result->data = scratch;
        result->size = request.out_size;
        result->status = A5_OK;
        return A5_OK;
    }
    if (status == A5_OK && request.out_size == 0) {
        fallback(result, jpeg->data, jpeg->size, A5_OK);
        return A5_OK;
    }
    if (status == A5_OK) {
        status = A5_EINTERNAL;
    }
    fallback(result, jpeg->data, jpeg->size, status);
    return status;
}

static int valid_rect(const A5GeometryRequest *request, const A5GeometryResult *value)
{
    return request != NULL && value != NULL && request->abi == A5_CAPABILITY_ABI &&
        value->abi == A5_CAPABILITY_ABI && request->width != 0 && request->height != 0 &&
        value->width != 0 && value->height != 0 && value->width <= request->width &&
        value->height <= request->height && value->x <= request->width - value->width &&
        value->y <= request->height - value->height;
}

int a5_adapter_geometry(A5FoundationSession *session, const A5GeometryRequest *request,
                        const A5GeometryResult *stock, A5GeometryResult *out)
{
    A5GeometryResult candidate;
    int status;
    if (out == NULL || request == NULL || stock == NULL || !valid_rect(request, stock)) {
        return A5_EINVAL;
    }
    *out = *stock;
    candidate.abi = A5_CAPABILITY_ABI;
    status = a5_foundation_geometry(session, request, &candidate);
    if (status == A5_OK && valid_rect(request, &candidate)) {
        *out = candidate;
        return A5_OK;
    }
    return status == A5_OK ? A5_EINTERNAL : status;
}
