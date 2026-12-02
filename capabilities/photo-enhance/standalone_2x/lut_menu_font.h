#ifndef A5_LUT_MENU_FONT_H
#define A5_LUT_MENU_FONT_H

#include <stdint.h>

typedef void *(*A5LutFontNewObjectFn)(void *,void *);
typedef void (*A5LutFontLockFn)(void *);
typedef void (*A5LutFontResourcesInitFn)(void *,void *);
typedef int (*A5LutFontGlyphFn)(void *,uint16_t);
typedef uint32_t (*A5LutFontGetVisibleFn)(void *);
/* Optional diagnostics sink.  The font resolver never requires it. */
typedef void (*A5LutFontTraceFn)(const char *);

typedef struct {
    A5LutFontNewObjectFn new_object;
    A5LutFontLockFn lock_object;
    A5LutFontResourcesInitFn resources_font_init;
    A5LutFontGlyphFn glyph_available;
    A5LutFontGetVisibleFn get_visible;
    void *resources_font_class;
    void *menu_shadow_text_class;
    void *core_group_class;
    void *font48_zh_descriptor;
    void *main_base;
    A5LutFontTraceFn trace;
    /* Optional until the GUI resolver has supplied it; 48ZH remains usable. */
    void *font38_zh_descriptor;
    /* Optional.  Kept last so existing designated/positional initializers
     * retain their ABI layout.  20ZH is used only through the explicit
     * getter; the resolver's native-menu scope is unchanged. */
    void *font20_zh_descriptor;
    void *font32_zh_descriptor;
} A5LutMenuFontApi;

/* All calls are on the established GUI thread.  Failure is deliberately
 * non-fatal: it leaves native fonts and all camera/LUT behavior unchanged. */
int a5_lut_menu_font_init(const A5LutMenuFontApi *api);
int a5_lut_menu_font_prepare(const char *const *labels,uint32_t count,
                             const char *const *extra_labels,uint32_t extra_count);
/* Starts one bounded, opt-in observation window for a menu opening.  This is
 * intentionally separate from `set_active`: a native redraw may toggle the
 * resolver more than once while the same list is alive. */
void a5_lut_menu_font_begin_session(uint64_t catalog_generation);
void a5_lut_menu_font_set_active(int active);
/* Read-only, bounded resolver telemetry. `caller` may be NULL. */
void a5_lut_menu_font_trace_request(void *descriptor,void *resource_class,void *caller);
/* Called by the EwLoadResource interposer. Returns NULL to preserve the
 * platform resolver; never creates or mutates a resource in this path. */
void *a5_lut_menu_font_resolve(void *descriptor,void *resource_class);
/* Returns an already prepared managed font for a private HUD.  This never
 * allocates, widens resolver scope, or activates a replacement. */
void *a5_lut_menu_font_get(unsigned size);
void a5_lut_menu_font_apply(void *universal_list_page);
int a5_lut_menu_font_status(char *out,uint32_t cap);

#endif
