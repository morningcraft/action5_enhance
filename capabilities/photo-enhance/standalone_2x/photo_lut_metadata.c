#include "photo_lut_metadata.h"

#include <limits.h>
#include <string.h>

#define TIFF_EXIF_IFD 0x8769U
#define TIFF_USER_COMMENT 0x9286U
#define TIFF_LONG 4U
#define TIFF_UNDEFINED 7U
#define TIFF_MAX_ENTRIES 2048U

static uint16_t get16(const uint8_t *p, int little) {
    return little ? (uint16_t)(p[0] | ((uint16_t)p[1] << 8))
                  : (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}

static uint32_t get32(const uint8_t *p, int little) {
    if (little) return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
                       ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | p[3];
}

static void put16(uint8_t *p, uint16_t v, int little) {
    if (little) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
    else { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
}

static void put32(uint8_t *p, uint32_t v, int little) {
    if (little) {
        p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
        p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
    } else {
        p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16);
        p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
    }
}

static int fits(size_t total, size_t offset, size_t count) {
    return offset <= total && count <= total - offset;
}

static size_t tiff_type_size(uint16_t type) {
    static const uint8_t sizes[] = { 0, 1, 1, 2, 4, 8, 1, 1,
                                     2, 4, 8, 4, 8, 4, 8, 8, 8, 8 };
    return type < sizeof(sizes) ? sizes[type] : 0U;
}

/* Validate all entry payload references before making any output changes. */
static int validate_ifd(const uint8_t *tiff, size_t length, uint32_t offset,
                        int little, uint16_t *count_out) {
    uint16_t count;
    size_t entries;
    uint16_t i;
    if (!offset || !fits(length, offset, 2U)) return 0;
    count = get16(tiff + offset, little);
    if (count > TIFF_MAX_ENTRIES || (size_t)count > (SIZE_MAX - 6U) / 12U)
        return 0;
    entries = (size_t)offset + 2U;
    if (!fits(length, entries, (size_t)count * 12U + 4U)) return 0;
    for (i = 0; i < count; ++i) {
        const uint8_t *entry = tiff + entries + (size_t)i * 12U;
        size_t unit = tiff_type_size(get16(entry + 2, little));
        uint32_t item_count = get32(entry + 4, little);
        size_t bytes;
        if (!unit || (size_t)item_count > SIZE_MAX / unit) return 0;
        bytes = (size_t)item_count * unit;
        if (bytes > 4U && !fits(length, get32(entry + 8, little), bytes)) return 0;
    }
    *count_out = count;
    return 1;
}

/* Decode exactly one Unicode scalar and advance.  Reject overlong and UTF-8
 * surrogate spellings so a caller cannot create invalid XML/UTF-16. */
static int utf8_next(const char **input, uint32_t *scalar) {
    const unsigned char *s = (const unsigned char *)*input;
    uint32_t cp;
    if (s[0] < 0x80U) { *scalar = s[0]; *input = (const char *)(s + 1); return 1; }
    if (s[0] >= 0xc2U && s[0] <= 0xdfU && (s[1] & 0xc0U) == 0x80U) {
        cp = ((uint32_t)(s[0] & 0x1fU) << 6) | (s[1] & 0x3fU);
        *scalar = cp; *input = (const char *)(s + 2); return 1;
    }
    if (s[0] >= 0xe0U && s[0] <= 0xefU && (s[1] & 0xc0U) == 0x80U &&
        (s[2] & 0xc0U) == 0x80U) {
        cp = ((uint32_t)(s[0] & 0x0fU) << 12) |
             ((uint32_t)(s[1] & 0x3fU) << 6) | (s[2] & 0x3fU);
        if (cp < 0x800U || (cp >= 0xd800U && cp <= 0xdfffU)) return 0;
        *scalar = cp; *input = (const char *)(s + 3); return 1;
    }
    if (s[0] >= 0xf0U && s[0] <= 0xf4U && (s[1] & 0xc0U) == 0x80U &&
        (s[2] & 0xc0U) == 0x80U && (s[3] & 0xc0U) == 0x80U) {
        cp = ((uint32_t)(s[0] & 0x07U) << 18) |
             ((uint32_t)(s[1] & 0x3fU) << 12) |
             ((uint32_t)(s[2] & 0x3fU) << 6) | (s[3] & 0x3fU);
        if (cp < 0x10000U || cp > 0x10ffffU) return 0;
        *scalar = cp; *input = (const char *)(s + 4); return 1;
    }
    return 0;
}

static int utf8_utf16_bytes(const char *utf8, size_t *bytes_out) {
    const char *at = utf8;
    size_t units = 0;
    while (*at) {
        uint32_t cp;
        if (!utf8_next(&at, &cp) || units > (SIZE_MAX / 2U) - (cp > 0xffffU ? 2U : 1U))
            return 0;
        units += cp > 0xffffU ? 2U : 1U;
    }
    *bytes_out = units * 2U;
    return 1;
}

static void write_utf16(uint8_t *out, const char *utf8, int little) {
    const char *at = utf8;
    while (*at) {
        uint32_t cp;
        (void)utf8_next(&at, &cp);
        if (cp <= 0xffffU) { put16(out, (uint16_t)cp, little); out += 2; }
        else {
            cp -= 0x10000U;
            put16(out, (uint16_t)(0xd800U + (cp >> 10)), little);
            put16(out + 2, (uint16_t)(0xdc00U + (cp & 0x3ffU)), little);
            out += 4;
        }
    }
}

int a5_lut_exif_comment(uint8_t *tiff, size_t capacity, uint32_t *length,
                        const char *utf8) {
    uint32_t original, root, exif = 0;
    uint16_t root_count, exif_count;
    size_t utf16_bytes, comment_bytes, ifd_offset, entries_offset, comment_offset, end;
    size_t exif_pointer_value = 0;
    int little;
    uint16_t i, new_count, insert;

    if (!tiff || !length || !utf8) return 0;
    original = *length;
    if (original > capacity || original < 8U || capacity > UINT32_MAX ||
        !utf8_utf16_bytes(utf8, &utf16_bytes) || utf16_bytes > UINT32_MAX - 8U)
        return 0;
    comment_bytes = 8U + utf16_bytes;
    little = tiff[0] == 'I' && tiff[1] == 'I';
    if (!little && !(tiff[0] == 'M' && tiff[1] == 'M')) return 0;
    if (get16(tiff + 2, little) != 42U) return 0;
    root = get32(tiff + 4, little);
    if (!validate_ifd(tiff, original, root, little, &root_count)) return 0;
    for (i = 0; i < root_count; ++i) {
        const uint8_t *entry = tiff + (size_t)root + 2U + (size_t)i * 12U;
        if (get16(entry, little) == TIFF_EXIF_IFD) {
            if (exif_pointer_value || get16(entry + 2, little) != TIFF_LONG ||
                get32(entry + 4, little) != 1U) return 0;
            exif_pointer_value = (size_t)root + 2U + (size_t)i * 12U + 8U;
            exif = get32(entry + 8, little);
        }
    }
    if (!exif || !validate_ifd(tiff, original, exif, little, &exif_count)) return 0;
    insert = exif_count;
    for (i = 0; i < exif_count; ++i) {
        const uint8_t *entry = tiff + (size_t)exif + 2U + (size_t)i * 12U;
        uint16_t tag = get16(entry, little);
        if (tag == TIFF_USER_COMMENT) {
            /* Never overwrite a comment owned by the camera or another tool. */
            return 0;
        }
        if (tag > TIFF_USER_COMMENT && insert == exif_count) insert = i;
    }
    new_count = (uint16_t)(exif_count + 1U);
    if ((size_t)new_count > (SIZE_MAX - 6U) / 12U) return 0;
    ifd_offset = ((size_t)original + 1U) & ~(size_t)1U;
    entries_offset = ifd_offset + 2U;
    if (ifd_offset > UINT32_MAX || entries_offset > SIZE_MAX - (size_t)new_count * 12U - 4U)
        return 0;
    comment_offset = entries_offset + (size_t)new_count * 12U + 4U;
    if (comment_offset > SIZE_MAX - comment_bytes) return 0;
    end = comment_offset + comment_bytes;
    if (end > capacity || comment_offset > UINT32_MAX || end > UINT32_MAX) return 0;

    /* All failure-prone work is above.  Existing payload offsets stay valid:
     * only the EXIF entry table is copied to fresh tail storage. */
    if (ifd_offset != original) tiff[original] = 0;
    put16(tiff + ifd_offset, new_count, little);
    const uint8_t *old_entries = tiff + (size_t)exif + 2U;
    uint8_t *entry = tiff + entries_offset + (size_t)insert * 12U;
    memcpy(tiff + entries_offset, old_entries, (size_t)insert * 12U);
    memcpy(entry + 12U, old_entries + (size_t)insert * 12U,
           (size_t)(exif_count - insert) * 12U + 4U);
    put16(entry, TIFF_USER_COMMENT, little);
    put16(entry + 2U, TIFF_UNDEFINED, little);
    put32(entry + 4U, (uint32_t)comment_bytes, little);
    put32(entry + 8U, (uint32_t)comment_offset, little);
    memcpy(tiff + comment_offset, "UNICODE\0", 8U);
    write_utf16(tiff + comment_offset + 8U, utf8, little);
    put32(tiff + exif_pointer_value, (uint32_t)ifd_offset, little);
    *length = (uint32_t)end;
    return 1;
}

static int xmp_escape_size(const char *utf8, size_t *out_size) {
    const unsigned char *at = (const unsigned char *)utf8;
    size_t total = 0;
    while (*at) {
        size_t add;
        const char *check = (const char *)at;
        uint32_t ignored;
        if (!utf8_next(&check, &ignored)) return 0;
        if (*at == '&') add = 5U;
        else if (*at == '<' || *at == '>') add = 4U;
        else if (*at == '\"') add = 6U;
        else if (*at == '\'') add = 6U;
        else add = (size_t)((const unsigned char *)check - at);
        if (total > SIZE_MAX - add) return 0;
        total += add;
        at = (const unsigned char *)check;
    }
    *out_size = total;
    return 1;
}

static uint8_t *copy_xmp_escaped(uint8_t *out, const char *utf8) {
    const unsigned char *at = (const unsigned char *)utf8;
    while (*at) {
        const char *next = (const char *)at;
        uint32_t ignored;
        (void)utf8_next(&next, &ignored);
        if (*at == '&') { memcpy(out, "&amp;", 5U); out += 5; }
        else if (*at == '<') { memcpy(out, "&lt;", 4U); out += 4; }
        else if (*at == '>') { memcpy(out, "&gt;", 4U); out += 4; }
        else if (*at == '\"') { memcpy(out, "&quot;", 6U); out += 6; }
        else if (*at == '\'') { memcpy(out, "&apos;", 6U); out += 6; }
        else { size_t n = (size_t)((const unsigned char *)next - at); memcpy(out, at, n); out += n; }
        at = (const unsigned char *)next;
    }
    return out;
}

static const uint8_t *find_bytes(const uint8_t *haystack, size_t haystack_size,
                                 const char *needle) {
    size_t needle_size = strlen(needle), i;
    if (!needle_size || needle_size > haystack_size) return 0;
    for (i = 0; i <= haystack_size - needle_size; ++i)
        if (!memcmp(haystack + i, needle, needle_size)) return haystack + i;
    return 0;
}

static int is_xmp_padding(const uint8_t *data, size_t size) {
    size_t i;
    for (i = 0; i < size; ++i)
        if (data[i] != ' ' && data[i] != '\t' && data[i] != '\r' && data[i] != '\n') return 0;
    return 1;
}

int a5_lut_xmp_put_description(uint8_t *packet, size_t size, const char *utf8) {
    static const char namespace_id[] = "http://ns.adobe.com/xap/1.0/";
    static const char property_before[] =
        "<dc:description xmlns:dc=\"http://purl.org/dc/elements/1.1/\"><rdf:Alt>"
        "<rdf:li xml:lang=\"x-default\">";
    static const char property_after[] = "</rdf:li></rdf:Alt></dc:description>";
    static const char close_description[] = "</rdf:Description>";
    static const char close_xmpmeta[] = "</x:xmpmeta>";
    static const char xpacket_end[] = "<?xpacket end=";
    const uint8_t *xml, *insert_at, *xmpmeta_end, *end_packet;
    size_t xml_size, escaped, insert_size, padding_size;
    uint16_t declared;

    if (!packet || !utf8 || size < 4U) return 0;
    if (packet[0] != 0xffU || packet[1] != 0xe1U) return 0;
    declared = (uint16_t)(((uint16_t)packet[2] << 8) | packet[3]);
    if (declared < 2U || size != (size_t)declared + 2U ||
        size < 4U + sizeof(namespace_id)) return 0;
    if (memcmp(packet + 4U, namespace_id, sizeof(namespace_id))) return 0;
    xml = packet + 4U + sizeof(namespace_id);
    xml_size = size - (size_t)(xml - packet);
    if (find_bytes(xml, xml_size, "dc:description")) return 0;
    insert_at = find_bytes(xml, xml_size, close_description);
    xmpmeta_end = find_bytes(xml, xml_size, close_xmpmeta);
    end_packet = find_bytes(xml, xml_size, xpacket_end);
    if (!insert_at || !xmpmeta_end || !end_packet ||
        insert_at > xmpmeta_end || xmpmeta_end > end_packet ||
        find_bytes(insert_at + strlen(close_description),
                   (size_t)(xmpmeta_end - (insert_at + strlen(close_description))),
                   close_description)) return 0;
    xmpmeta_end += strlen(close_xmpmeta);
    if (!is_xmp_padding(xmpmeta_end, (size_t)(end_packet - xmpmeta_end)) ||
        !xmp_escape_size(utf8, &escaped) ||
        sizeof(property_before) - 1U > SIZE_MAX - (sizeof(property_after) - 1U) ||
        sizeof(property_before) + sizeof(property_after) - 2U > SIZE_MAX - escaped)
        return 0;
    insert_size = sizeof(property_before) + sizeof(property_after) - 2U + escaped;
    padding_size = (size_t)(end_packet - xmpmeta_end);
    if (insert_size > padding_size) return 0;

    /* All checks precede the first mutation; xpacket end and trailing packet
     * bytes keep their original offsets and values. */
    memmove((uint8_t *)insert_at + insert_size, insert_at,
            (size_t)(xmpmeta_end - insert_at));
    memcpy((uint8_t *)insert_at, property_before, sizeof(property_before) - 1U);
    (void)copy_xmp_escaped((uint8_t *)insert_at + sizeof(property_before) - 1U, utf8);
    memcpy((uint8_t *)insert_at + sizeof(property_before) - 1U + escaped,
           property_after, sizeof(property_after) - 1U);
    return 1;
}
