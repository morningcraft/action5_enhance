#define _GNU_SOURCE
#include "engineering_gate.h"
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

#ifndef A5_DEVTOOLS_LIBRARY
#define A5_DEVTOOLS_LIBRARY "/data/local/a5-2x/devtools-ui/liba5_devtools_gui.so"
#endif

static const A5EngineeringControls *controls;
static A5GuiCallback factory_text, debug_page;
static void (*set_visible)(void *, uint8_t);
static void *(*get_root)(void *);
static int shown;
static void *shown_page;
static uint64_t next_check;

static void apply_factory_text(void *page) {
    int enabled = controls && controls->enabled();
    if (enabled) factory_text(page);
    else set_visible((char *)page + 0xee98, 0);
    shown = enabled;
    shown_page = page;
}

static void open_debug_page(void *page) {
    if (controls && controls->enabled()) debug_page(page);
}

void a5_engineering_init(void) {
    factory_text = dlsym(RTLD_DEFAULT, "LiveviewLiveviewPage_onShowFactoryText");
    debug_page = dlsym(RTLD_DEFAULT, "CameraCtrlCameraCtrlPage_ShowDebugPage");
    set_visible = dlsym(RTLD_DEFAULT, "CoreGroup__OnSetVisible");
    get_root = dlsym(RTLD_DEFAULT, "CoreView_GetRoot");
    const char *load = getenv("A5_DEVTOOLS_UI");
    if (!load || strcmp(load, "1")) return;
    void *handle = dlopen(A5_DEVTOOLS_LIBRARY, RTLD_NOW | RTLD_LOCAL);
    if (!handle) return;
    A5EngineeringProvider provider = dlsym(handle, "a5_devtools_controls");
    const A5EngineeringControls *candidate = provider ? provider() : NULL;
    if (candidate && candidate->version == 1 && candidate->enabled &&
            candidate->observe && candidate->update) {
        controls = candidate;
    } else {
        dlclose(handle);
    }
}

A5GuiCallback a5_engineering_slot(void *object, A5GuiCallback callback) {
    if (!object || !callback) return callback;
    if (controls) controls->observe(object);
    if (set_visible && callback == factory_text) return apply_factory_text;
    if (callback == debug_page) return open_debug_page;
    return callback;
}

void a5_engineering_refresh(uint64_t now, void *liveview) {
    if (!controls || now < next_check || !liveview || !get_root || !get_root(liveview)) return;
    next_check = now + 500000000ULL;
    if (factory_text && set_visible &&
            (liveview != shown_page || controls->enabled() != shown))
        apply_factory_text(liveview);
    if (shown) controls->update(now);
}
