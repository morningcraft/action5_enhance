#include "a5_capability.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Minimal photo-geometry slot example.
 *
 * This is deliberately not a useful crop algorithm: it mirrors the geometry
 * table used by the existing photo package so the ABI, bounds checks and
 * host-side harness can be exercised without a camera.
 *
 * Replace the implementation, keep the ABI and slot declaration, and add the
 * other exports only for slots listed in capability.json.
 */

static const A5CapabilityInfo capability = {
    .abi = A5_CAPABILITY_ABI,
    .slots = A5_SLOT_PHOTO_GEOMETRY,
    .id = "sdk-example-geometry",
    .version = "0.1.0",
};

const A5CapabilityInfo *a5_capability_info(void)
{
    return &capability;
}

static void set_error(char *error, size_t error_size, const char *text)
{
    if (error == NULL || error_size == 0 || text == NULL) {
        return;
    }
    size_t index = 0;
    while (index + 1 < error_size && text[index] != '\0') {
        error[index] = text[index];
        index++;
    }
    error[index] = '\0';
}

static int fail(char *error, size_t error_size, int code, const char *text)
{
    set_error(error, error_size, text);
    return code;
}

int a5_slot_photo_geometry(const A5GeometryRequest *request,
                           A5GeometryResult *result,
                           char *error, size_t error_size)
{
    if (request == NULL || result == NULL) {
        return fail(error, error_size, A5_EINVAL, "missing geometry request");
    }
    if (request->abi != A5_CAPABILITY_ABI || result->abi != A5_CAPABILITY_ABI) {
        return fail(error, error_size, A5_EINVAL, "unsupported geometry ABI");
    }
    if (request->width == 0 || request->height == 0) {
        return fail(error, error_size, A5_EINVAL, "empty source frame");
    }

    uint32_t x = 0, y = 0, width = request->width, height = request->height;
    switch (request->mode) {
    case A5_CROP_CENTER_2X:
        if ((request->width & 1u) != 0 || (request->height & 1u) != 0) {
            return fail(error, error_size, A5_EINVAL, "odd frame cannot be halved cleanly");
        }
        width = request->width / 2u;
        height = request->height / 2u;
        x = (request->width - width) / 2u;
        y = (request->height - height) / 2u;
        break;
    case A5_CROP_SQUARE: {
        uint32_t side = request->width < request->height ? request->width : request->height;
        width = height = side;
        x = (request->width - side) / 2u;
        y = (request->height - side) / 2u;
        break;
    }
    case A5_CROP_SCOPE: {
        uint32_t scope = (request->width * 3052u + 7295u) / 7296u;
        if (scope == 0 || scope > request->height) {
            return fail(error, error_size, A5_ESIZE, "frame too short for scope ratio");
        }
        height = scope;
        y = (request->height - scope) / 2u;
        break;
    }
    case A5_CROP_FULL:
        break;
    default:
        return fail(error, error_size, A5_EINVAL, "unknown geometry mode");
    }

    if (width == 0 || height == 0 || x > request->width - width ||
        y > request->height - height) {
        return fail(error, error_size, A5_ESIZE, "geometry exceeds source frame");
    }
    result->x = x;
    result->y = y;
    result->width = width;
    result->height = height;
    return A5_OK;
}
