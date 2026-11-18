#ifndef A5_DNG_PREVIEW_METADATA_H
#define A5_DNG_PREVIEW_METADATA_H

#include <stddef.h>
#include <stdint.h>

/*
 * Correct only the two JPEG preview dimensions in a DJI classic-TIFF DNG
 * header.  `thumb` and `screen` are bounded prefixes of those payloads. Pass
 * NULL/0 for either when the writer header already contains that JPEG: its
 * validated StripOffsets/StripByteCounts range is used instead.
 *
 * Returns 1 when dimensions were changed, 0 when both declarations already
 * match their JPEG SOF dimensions, or -1 for an unsupported/malformed input.
 * On -1 no byte in `tiff` is modified.
 */
int a5_dng_fix_preview_dimensions(uint8_t *tiff, size_t tiff_size,
                                  const uint8_t *thumb, size_t thumb_size,
                                  const uint8_t *screen, size_t screen_size);

#endif
