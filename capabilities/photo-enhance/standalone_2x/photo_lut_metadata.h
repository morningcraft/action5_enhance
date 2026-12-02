#ifndef A5_PHOTO_LUT_METADATA_H
#define A5_PHOTO_LUT_METADATA_H

#include <stddef.h>
#include <stdint.h>

/*
 * Add this module's EXIF UserComment to a classic TIFF blob produced by the
 * vendor JPEG writer.  The caller supplies writable tail capacity.  On any
 * failure the buffer and *length are left untouched.
 */
int a5_lut_exif_comment(uint8_t *tiff, size_t capacity, uint32_t *length,
                        const char *utf8);

/* Put dc:description into an existing padded Adobe XMP APP1 packet without
 * changing its byte length.  Existing dc:description is deliberately not
 * replaced; callers must retain an existing vendor value. */
int a5_lut_xmp_put_description(uint8_t *packet, size_t size,
                               const char *utf8);

#endif
