#ifndef A5_LUT_CATALOG_H
#define A5_LUT_CATALOG_H
#include <stdint.h>
#define A5_CATALOG_VISIBLE 1U
#define A5_CATALOG_BUILTIN 2U
#define A5_CATALOG_MAX 512U
typedef struct {
 uint32_t id,flags;
 char name[96],path[256];
 uint8_t sha256[32];
} A5CatalogEntry;
typedef struct {
 uint64_t generation;
 uint32_t count;
 A5CatalogEntry entries[A5_CATALOG_MAX];
} A5CatalogSnapshot;
int a5_catalog_snapshot(A5CatalogSnapshot *out);
/* Separate filtered snapshots. Profiles: 1 standard RGB, 2 DJI D-Log M,
 * 3 HLG. Missing/invalid views fail closed; never seed photo builtins. */
int a5_catalog_video_snapshot(unsigned profile,A5CatalogSnapshot *out);
int a5_catalog_video_lookup(unsigned profile,uint32_t id,A5CatalogEntry *out);
int a5_catalog_video_is_visible(unsigned profile,uint32_t id);
uint32_t a5_catalog_video_first_visible(unsigned profile);
int a5_catalog_lookup(uint32_t id,A5CatalogEntry *out);
int a5_catalog_is_visible(uint32_t id);
uint32_t a5_catalog_first_visible(void);
uint64_t a5_catalog_generation(void);
int a5_catalog_request_scan(uint64_t *token);
int a5_catalog_scan_complete(uint64_t token,uint32_t *count,uint32_t *invalid);
#endif
