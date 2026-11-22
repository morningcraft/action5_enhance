#include "a5_capability.h"

#include <stddef.h>
#include <stdint.h>
#include <string.h>

static const A5CapabilityInfo capability = {
    .abi = A5_CAPABILITY_ABI,
    .slots = A5_SLOT_PREVIEW_FRAME,
    .id = "sdk-example-preview-marker",
    .version = "0.1.0",
};

const A5CapabilityInfo *a5_capability_info(void) { return &capability; }

static void message(char *error, size_t capacity, const char *text)
{
    if (error != NULL && capacity != 0) {
        size_t i = 0;
        while (i + 1 < capacity && text[i] != '\0') { error[i] = text[i]; ++i; }
        error[i] = '\0';
    }
}

static int reject(char *error, size_t capacity, int code, const char *text)
{
    message(error, capacity, text);
    return code;
}

static int overlaps(const void *left, size_t left_size, const void *right, size_t right_size)
{
    uintptr_t a = (uintptr_t)left, b = (uintptr_t)right;
    if (left_size > UINTPTR_MAX - a || right_size > UINTPTR_MAX - b) return 1;
    return a < b + right_size && b < a + left_size;
}

int a5_slot_preview_frame(A5PreviewRequest *request, char *error, size_t error_size)
{
    size_t pixels, bytes;
    if (request == NULL || request->abi != A5_CAPABILITY_ABI || request->data == NULL ||
        request->out == NULL || request->width < 2 || request->height < 2) {
        return reject(error, error_size, A5_EINVAL, "invalid preview request");
    }
    if (request->pixel_format != A5_PIXEL_RGBA) {
        return reject(error, error_size, A5_ENOSYS, "RGBA preview required");
    }
    if (request->width > SIZE_MAX / request->height) {
        return reject(error, error_size, A5_ESIZE, "frame dimensions overflow");
    }
    pixels = (size_t)request->width * request->height;
    if (pixels > SIZE_MAX / 4u) {
        return reject(error, error_size, A5_ESIZE, "frame size overflow");
    }
    bytes = pixels * 4u;
    if (request->size != bytes || request->out_capacity < bytes ||
        overlaps(request->data, request->size, request->out, request->out_capacity)) {
        return reject(error, error_size, A5_ESIZE, "insufficient or aliased output");
    }
    memcpy(request->out, request->data, bytes);
    /* RGBA, opaque cyan in the top-left 2x2 display-only pixels. */
    for (uint32_t y = 0; y != 2; ++y) {
        for (uint32_t x = 0; x != 2; ++x) {
            uint8_t *pixel = request->out + ((size_t)y * request->width + x) * 4u;
            pixel[0] = 0; pixel[1] = 255; pixel[2] = 255; pixel[3] = 255;
        }
    }
    request->out_size = bytes;
    return A5_OK;
}
