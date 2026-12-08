#include "dng_preview_metadata.h"

#define A5_DNG_MAX_HEADER (1024U * 1024U)
#define A5_DNG_MAX_JPEG_PREFIX 2048U
#define A5_DNG_MAX_IFD_ENTRIES 512U

#define TIFF_BYTE 1U
#define TIFF_SHORT 3U
#define TIFF_LONG 4U

#define TAG_NEW_SUBFILE_TYPE 254U
#define TAG_IMAGE_WIDTH 256U
#define TAG_IMAGE_LENGTH 257U
#define TAG_COMPRESSION 259U
#define TAG_SUB_IFDS 330U
#define TAG_DNG_VERSION 50706U
#define TAG_CFA_REPEAT_PATTERN_DIM 33421U
#define TAG_CFA_PATTERN 33422U

typedef struct {
    uint32_t ifd_offset;
    size_t ifd_end;
    size_t width_value_offset;
    size_t height_value_offset;
    uint16_t width_type;
    uint16_t height_type;
    size_t jpeg_offset;
    size_t jpeg_size;
} A5PreviewIfd;

static uint16_t get16(const uint8_t *p, int little_endian) {
    return little_endian ? (uint16_t)(p[0] | ((uint16_t)p[1] << 8))
                         : (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}

static uint32_t get32(const uint8_t *p, int little_endian) {
    if (little_endian) {
        return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
               ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
    }
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | p[3];
}

static void put16(uint8_t *p, uint16_t value, int little_endian) {
    if (little_endian) {
        p[0] = (uint8_t)value;
        p[1] = (uint8_t)(value >> 8);
    } else {
        p[0] = (uint8_t)(value >> 8);
        p[1] = (uint8_t)value;
    }
}

static void put32(uint8_t *p, uint32_t value, int little_endian) {
    if (little_endian) {
        p[0] = (uint8_t)value;
        p[1] = (uint8_t)(value >> 8);
        p[2] = (uint8_t)(value >> 16);
        p[3] = (uint8_t)(value >> 24);
    } else {
        p[0] = (uint8_t)(value >> 24);
        p[1] = (uint8_t)(value >> 16);
        p[2] = (uint8_t)(value >> 8);
        p[3] = (uint8_t)value;
    }
}

static int fits(size_t total, size_t offset, size_t length) {
    return offset <= total && length <= total - offset;
}

static int inline_scalar(const uint8_t *entry, int little_endian,
                         uint16_t type, uint32_t count, uint32_t *value) {
    if (count != 1U || (type != TIFF_SHORT && type != TIFF_LONG)) return 0;
    *value = type == TIFF_SHORT ? get16(entry + 8, little_endian)
                                : get32(entry + 8, little_endian);
    return 1;
}

/* Scan only marker segments before SOS.  The JPEG byte buffer need not carry
 * entropy or EOI: production passes the local 2048-byte writer descriptor. */
static int jpeg_sof_dimensions(const uint8_t *jpeg, size_t jpeg_size,
                               uint16_t *width, uint16_t *height) {
    size_t at = 2;
    int found = 0;
    if (!jpeg || jpeg_size < 4U || jpeg_size > A5_DNG_MAX_JPEG_PREFIX ||
        jpeg[0] != 0xffU || jpeg[1] != 0xd8U) return 0;
    while (at < jpeg_size) {
        uint8_t marker;
        uint16_t length;
        if (jpeg[at++] != 0xffU) return 0;
        while (at < jpeg_size && jpeg[at] == 0xffU) at++;
        if (at >= jpeg_size) return 0;
        marker = jpeg[at++];
        if (marker == 0xdaU) return found;
        if (marker == 0xd9U || marker == 0x00U ||
            marker == 0xd8U || marker == 0x01U ||
            (marker >= 0xd0U && marker <= 0xd7U)) return 0;
        if (!fits(jpeg_size, at, 2U)) return 0;
        length = (uint16_t)(((uint16_t)jpeg[at] << 8) | jpeg[at + 1]);
        if (length < 2U || !fits(jpeg_size, at, length)) return 0;
        if (marker == 0xc0U || marker == 0xc2U) {
            uint16_t w, h;
            if (found || length < 8U || jpeg[at + 2] == 0U) return 0;
            h = (uint16_t)(((uint16_t)jpeg[at + 3] << 8) | jpeg[at + 4]);
            w = (uint16_t)(((uint16_t)jpeg[at + 5] << 8) | jpeg[at + 6]);
            if (!w || !h) return 0;
            *width = w;
            *height = h;
            found = 1;
        }
        at += length;
    }
    return found;
}

static int parse_preview_ifd(const uint8_t *tiff, size_t size, int little_endian,
                             uint32_t offset, uint32_t expected_subfile_type,
                             uint32_t expected_compression, int require_cfa,
                             A5PreviewIfd *out) {
    uint16_t count;
    size_t entries_end;
    int have_subfile = 0, have_width = 0, have_height = 0, have_compression = 0;
    int have_strip_offset = 0, have_strip_count = 0;
    int have_cfa_dims = 0, have_cfa_pattern = 0;
    uint32_t width = 0, height = 0, strip_offset = 0, strip_count = 0;
    if (!offset || !fits(size, offset, 2U)) return 0;
    count = get16(tiff + offset, little_endian);
    if (!count || count > A5_DNG_MAX_IFD_ENTRIES ||
        (size_t)count > (SIZE_MAX - (size_t)offset - 6U) / 12U) return 0;
    entries_end = (size_t)offset + 2U + (size_t)count * 12U;
    if (!fits(size, entries_end, 4U)) return 0;
    for (uint16_t index = 0; index < count; ++index) {
        const uint8_t *entry = tiff + (size_t)offset + 2U + (size_t)index * 12U;
        uint16_t tag = get16(entry, little_endian);
        uint16_t type = get16(entry + 2, little_endian);
        uint32_t item_count = get32(entry + 4, little_endian);
        uint32_t value = 0;
        switch (tag) {
        case TAG_NEW_SUBFILE_TYPE:
            if (have_subfile || !inline_scalar(entry, little_endian, type, item_count, &value) ||
                value != expected_subfile_type) return 0;
            have_subfile = 1;
            break;
        case TAG_IMAGE_WIDTH:
            if (have_width || !inline_scalar(entry, little_endian, type, item_count, &value) || !value) return 0;
            have_width = 1; width = value;
            if (out) { out->width_value_offset = (size_t)(entry - tiff) + 8U; out->width_type = type; }
            break;
        case TAG_IMAGE_LENGTH:
            if (have_height || !inline_scalar(entry, little_endian, type, item_count, &value) || !value) return 0;
            have_height = 1; height = value;
            if (out) { out->height_value_offset = (size_t)(entry - tiff) + 8U; out->height_type = type; }
            break;
        case TAG_COMPRESSION:
            if (have_compression || !inline_scalar(entry, little_endian, type, item_count, &value) || value != expected_compression) return 0;
            have_compression = 1;
            break;
        case 273U:
            if (have_strip_offset || !inline_scalar(entry, little_endian, type, item_count, &value) || !value) return 0;
            have_strip_offset = 1; strip_offset = value;
            break;
        case 279U:
            if (have_strip_count || !inline_scalar(entry, little_endian, type, item_count, &value) || !value) return 0;
            have_strip_count = 1; strip_count = value;
            break;
        case TAG_CFA_REPEAT_PATTERN_DIM:
            if (require_cfa && (have_cfa_dims || type != TIFF_SHORT || item_count != 2U ||
                get16(entry + 8, little_endian) != 2U || get16(entry + 10, little_endian) != 2U)) return 0;
            if (require_cfa) have_cfa_dims = 1;
            break;
        case TAG_CFA_PATTERN:
            if (require_cfa && (have_cfa_pattern || type != TIFF_BYTE || item_count != 4U)) return 0;
            if (require_cfa) have_cfa_pattern = 1;
            break;
        default:
            break;
        }
    }
    if (!have_subfile || !have_width || !have_height || !have_compression ||
        !have_strip_offset || !have_strip_count ||
        (require_cfa && (!have_cfa_dims || !have_cfa_pattern))) return 0;
    if (require_cfa && !((width == 7296U && height == 5472U) ||
                         (width == 8000U && height == 4512U))) return 0;
    if (out) {
        out->ifd_offset = offset; out->ifd_end = entries_end + 4U;
        out->jpeg_offset = strip_offset; out->jpeg_size = strip_count;
    }
    return 1;
}

static int ranges_overlap(size_t first_begin, size_t first_end,
                          size_t second_begin, size_t second_end) {
    return first_begin < second_end && second_begin < first_end;
}

static uint32_t preview_value(const uint8_t *tiff, size_t value_offset,
                              uint16_t type, int little_endian) {
    return type == TIFF_SHORT ? get16(tiff + value_offset, little_endian)
                              : get32(tiff + value_offset, little_endian);
}

int a5_dng_fix_preview_dimensions(uint8_t *tiff, size_t tiff_size,
                                  const uint8_t *thumb, size_t thumb_size,
                                  const uint8_t *screen, size_t screen_size) {
    int little_endian;
    uint32_t root, subifd_table, raw_offset, screen_offset;
    uint16_t root_count;
    int have_dng_version = 0, have_subifds = 0;
    A5PreviewIfd root_preview = {0}, raw_preview = {0}, screen_preview = {0};
    uint16_t thumb_w, thumb_h, screen_w, screen_h;
    const uint8_t *thumb_jpeg, *screen_jpeg;
    size_t thumb_jpeg_size, screen_jpeg_size;
    int changed;

    if (!tiff || tiff_size < 8U || tiff_size > A5_DNG_MAX_HEADER ||
        ((!thumb) != (thumb_size == 0U)) || ((!screen) != (screen_size == 0U))) return -1;
    if ((tiff[0] == 'I' && tiff[1] == 'I')) little_endian = 1;
    else if (tiff[0] == 'M' && tiff[1] == 'M') little_endian = 0;
    else return -1;
    if (get16(tiff + 2, little_endian) != 42U) return -1;
    root = get32(tiff + 4, little_endian);
    if (!root || !fits(tiff_size, root, 2U)) return -1;
    root_count = get16(tiff + root, little_endian);
    if (!root_count || root_count > A5_DNG_MAX_IFD_ENTRIES ||
        (size_t)root_count > (SIZE_MAX - (size_t)root - 6U) / 12U ||
        !fits(tiff_size, (size_t)root + 2U + (size_t)root_count * 12U, 4U)) return -1;
    for (uint16_t index = 0; index < root_count; ++index) {
        const uint8_t *entry = tiff + (size_t)root + 2U + (size_t)index * 12U;
        uint16_t tag = get16(entry, little_endian);
        uint16_t type = get16(entry + 2, little_endian);
        uint32_t count = get32(entry + 4, little_endian);
        uint32_t value = get32(entry + 8, little_endian);
        if (tag == TAG_DNG_VERSION) {
            if (have_dng_version || type != TIFF_BYTE || count != 4U ||
                entry[8] != 1U || entry[9] != 4U || entry[10] != 0U || entry[11] != 0U) return -1;
            have_dng_version = 1;
        } else if (tag == TAG_SUB_IFDS) {
            if (have_subifds || type != TIFF_LONG || count != 2U || !value ||
                !fits(tiff_size, value, 8U)) return -1;
            subifd_table = value;
            have_subifds = 1;
        }
    }
    if (!have_dng_version || !have_subifds ||
        !parse_preview_ifd(tiff, tiff_size, little_endian, root, 1U, 7U, 0, &root_preview)) return -1;
    raw_offset = get32(tiff + subifd_table, little_endian);
    screen_offset = get32(tiff + subifd_table + 4U, little_endian);
    if (!raw_offset || !screen_offset || raw_offset == screen_offset || raw_offset == root || screen_offset == root ||
        !parse_preview_ifd(tiff, tiff_size, little_endian, raw_offset, 0U, 1U, 1, &raw_preview) ||
        !parse_preview_ifd(tiff, tiff_size, little_endian, screen_offset, 1U, 7U, 0, &screen_preview) ||
        ranges_overlap(root_preview.ifd_offset, root_preview.ifd_end, raw_preview.ifd_offset, raw_preview.ifd_end) ||
        ranges_overlap(root_preview.ifd_offset, root_preview.ifd_end, screen_preview.ifd_offset, screen_preview.ifd_end) ||
        ranges_overlap(raw_preview.ifd_offset, raw_preview.ifd_end, screen_preview.ifd_offset, screen_preview.ifd_end) ||
        ranges_overlap(root_preview.jpeg_offset, root_preview.jpeg_offset + root_preview.jpeg_size,
                       screen_preview.jpeg_offset, screen_preview.jpeg_offset + screen_preview.jpeg_size) ||
        ranges_overlap(root_preview.jpeg_offset, root_preview.jpeg_offset + root_preview.jpeg_size,
                       root_preview.ifd_offset, root_preview.ifd_end) ||
        ranges_overlap(root_preview.jpeg_offset, root_preview.jpeg_offset + root_preview.jpeg_size,
                       raw_preview.ifd_offset, raw_preview.ifd_end) ||
        ranges_overlap(root_preview.jpeg_offset, root_preview.jpeg_offset + root_preview.jpeg_size,
                       screen_preview.ifd_offset, screen_preview.ifd_end) ||
        ranges_overlap(screen_preview.jpeg_offset, screen_preview.jpeg_offset + screen_preview.jpeg_size,
                       root_preview.ifd_offset, root_preview.ifd_end) ||
        ranges_overlap(screen_preview.jpeg_offset, screen_preview.jpeg_offset + screen_preview.jpeg_size,
                       raw_preview.ifd_offset, raw_preview.ifd_end) ||
        ranges_overlap(screen_preview.jpeg_offset, screen_preview.jpeg_offset + screen_preview.jpeg_size,
                       screen_preview.ifd_offset, screen_preview.ifd_end) ||
        root_preview.jpeg_offset + root_preview.jpeg_size > raw_preview.jpeg_offset ||
        screen_preview.jpeg_offset + screen_preview.jpeg_size > raw_preview.jpeg_offset) return -1;
    /* Older writer ABI hands us a TIFF-only header plus separate preview
     * descriptors; the current ABI includes both previews before raw CFA. */
    if ((!thumb && !fits(tiff_size, root_preview.jpeg_offset, root_preview.jpeg_size)) ||
        (!screen && !fits(tiff_size, screen_preview.jpeg_offset, screen_preview.jpeg_size))) return -1;
    thumb_jpeg = thumb ? thumb : tiff + root_preview.jpeg_offset;
    thumb_jpeg_size = thumb ? thumb_size : (root_preview.jpeg_size < A5_DNG_MAX_JPEG_PREFIX ? root_preview.jpeg_size : A5_DNG_MAX_JPEG_PREFIX);
    screen_jpeg = screen ? screen : tiff + screen_preview.jpeg_offset;
    screen_jpeg_size = screen ? screen_size : (screen_preview.jpeg_size < A5_DNG_MAX_JPEG_PREFIX ? screen_preview.jpeg_size : A5_DNG_MAX_JPEG_PREFIX);
    if (!jpeg_sof_dimensions(thumb_jpeg, thumb_jpeg_size, &thumb_w, &thumb_h) ||
        !jpeg_sof_dimensions(screen_jpeg, screen_jpeg_size, &screen_w, &screen_h)) return -1;

    changed = preview_value(tiff, root_preview.width_value_offset, root_preview.width_type, little_endian) != thumb_w ||
              preview_value(tiff, root_preview.height_value_offset, root_preview.height_type, little_endian) != thumb_h ||
              preview_value(tiff, screen_preview.width_value_offset, screen_preview.width_type, little_endian) != screen_w ||
              preview_value(tiff, screen_preview.height_value_offset, screen_preview.height_type, little_endian) != screen_h;
    /* All input validation completed above.  These are the only writes. */
    if (changed) {
        if (root_preview.width_type == TIFF_SHORT) put16(tiff + root_preview.width_value_offset, thumb_w, little_endian);
        else put32(tiff + root_preview.width_value_offset, thumb_w, little_endian);
        if (root_preview.height_type == TIFF_SHORT) put16(tiff + root_preview.height_value_offset, thumb_h, little_endian);
        else put32(tiff + root_preview.height_value_offset, thumb_h, little_endian);
        if (screen_preview.width_type == TIFF_SHORT) put16(tiff + screen_preview.width_value_offset, screen_w, little_endian);
        else put32(tiff + screen_preview.width_value_offset, screen_w, little_endian);
        if (screen_preview.height_type == TIFF_SHORT) put16(tiff + screen_preview.height_value_offset, screen_h, little_endian);
        else put32(tiff + screen_preview.height_value_offset, screen_h, little_endian);
    }
    return changed ? 1 : 0;
}
