/* Passive, on-demand diagnostics on the existing stock GUI thread. */
#define _GNU_SOURCE
#include "scene.h"
#include "engineering_gate.h"

#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct { void *object, *function; } Slot;
typedef void (*Callback)(void *);
typedef Slot (*NewSlot)(void *, Callback);
typedef void (*Signal)(Slot, void *);
typedef unsigned (*State)(void *);

static NewSlot native_slot;
static Signal native_signal;
static void (*lock_object)(void *);
static void (*unlock_object)(void *);
static void *(*get_root)(void *);
static void *(*get_auto)(void *, void *);
static State enabled, running;
static void *system_class, *app_class, *system_object, *liveview;
static void *pages_desc, *pages_class, *position_desc, *position_class;
static void *grid_class, *grid_image_class;
static uintptr_t liveview_callback;
static A5SceneNotify *notify;
static pthread_t gui_thread;
static int display = -1;
static _Thread_local unsigned signal_depth;

static void resolve_scene(void) {
    char exe[256];
    ssize_t length = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
    if (length < 0 || length == sizeof(exe) - 1) return;
    exe[length] = 0;
    if (!strcmp(exe, "/usr/bin/dji_gui_on_disp0")) display = 0;
    if (!strcmp(exe, "/usr/bin/dji_gui_on_disp1")) display = 1;
    if (display < 0) return;
    // boot.py admits the exact supported executables before enabling the preload.
    Dl_info info;
    void *probe = dlsym(RTLD_DEFAULT, "CoreGroup_Add");
    if (!probe || !dladdr(probe, &info)) return;
    liveview_callback = (uintptr_t)info.dli_fbase + (display ? 0x8ab630UL : 0x8da740UL);
    system_class = dlsym(RTLD_DEFAULT, "__vmt_ArchwaySystem");
    app_class = dlsym(RTLD_DEFAULT, display ? "__vmt_OsmoGuiBottomLCD" : "__vmt_OsmoGuiOsmoApp");
    lock_object = dlsym(RTLD_DEFAULT, "EwLockObject");
    unlock_object = dlsym(RTLD_DEFAULT, "EwUnlockObject");
    get_root = dlsym(RTLD_DEFAULT, "CoreView_GetRoot");
    get_auto = dlsym(RTLD_DEFAULT, "EwGetAutoObject");
    enabled = dlsym(RTLD_DEFAULT, "ArchwaySystem_OnGetDeviceEnable");
    running = dlsym(RTLD_DEFAULT, "ArchwaySystem_IsDeviceRunning");
    pages_desc = dlsym(RTLD_DEFAULT, "ArchwaygPages");
    pages_class = dlsym(RTLD_DEFAULT, "__vmt_ArchwayPages");
    position_desc = dlsym(RTLD_DEFAULT, "DeviceLiveviewgPosition");
    position_class = dlsym(RTLD_DEFAULT, "__vmt_DeviceLiveviewPosition");
    grid_class = dlsym(RTLD_DEFAULT, "__vmt_LiveviewGridPage");
    grid_image_class = dlsym(RTLD_DEFAULT, "__vmt_DjiWebView2Image");
    if (system_class && app_class && lock_object && unlock_object && get_root && enabled && running)
        notify = a5_scene_map(A5_RUN);
}

__attribute__((constructor)) static void initialize(void) {
    native_slot = dlsym(RTLD_NEXT, "EwNewSlot");
    native_signal = dlsym(RTLD_NEXT, "EwSignal");
    resolve_scene();
    if (display >= 0) a5_engineering_init();
}

__attribute__((visibility("default"))) Slot EwNewSlot(void *object, Callback callback) {
    if (!native_slot) native_slot = dlsym(RTLD_NEXT, "EwNewSlot");
    if (!native_slot) return (Slot){0};
    if (display < 0 || !object) return native_slot(object, callback);
    Slot slot = native_slot(object, a5_engineering_slot(object, callback));
    if (!lock_object || !unlock_object) return slot;

    if (!system_object && a5_scene_pointer(object, 0x18) == system_class) {
        lock_object(object);
        system_object = object;
    }
    if ((uintptr_t)callback == liveview_callback) {
        gui_thread = pthread_self();
        if (object != liveview) {
            lock_object(object);
            if (liveview) unlock_object(liveview);
            liveview = object;
        }
    }
    return slot;
}

static uint64_t get_start_ticks(void) {
    char line[1024];
    FILE *file = fopen("/proc/self/stat", "r");
    if (!file) return 0;
    char *read = fgets(line, sizeof(line), file);
    fclose(file);
    char *field = read ? strrchr(line, ')') : NULL;
    if (!field) return 0;
    char *save = NULL;
    field = strtok_r(field + 1, " ", &save);
    for (unsigned index = 3; index < 22 && field; ++index)
        field = strtok_r(NULL, " ", &save);
    if (!field) return 0;
    char *end;
    errno = 0;
    uint64_t ticks = strtoull(field, &end, 10);
    return errno || *end ? 0 : ticks;
}

static A5UIScene collect_scene(void) {
    A5UIScene scene = {.usb_dialog = -1, .photo_aspect = -1, .photo_zoom = -1};
    if (!system_object || enabled(system_object) != 1 || running(system_object) != 1)
        return scene;
    scene.power_allowed = 1;
    scene.liveview = liveview;
    void *app = get_root(liveview);
    if (!app || a5_scene_pointer(app, 0x18) != app_class) return scene;
    scene.app = app;
    void *layer = a5_scene_pointer(app, 0x4b8);
    if (layer && a5_scene_pointer(layer, 0x188) == app) scene.menu_layer = layer;
    if (get_auto && pages_desc && pages_class) scene.pages = get_auto(pages_desc, pages_class);
    if (get_auto && position_desc && position_class) scene.position = get_auto(position_desc, position_class);
    scene.pages_class = pages_class;
    scene.position_class = position_class;
    scene.grid_class = grid_class;
    scene.grid_image_class = grid_image_class;
    return scene;
}

__attribute__((visibility("default"))) void EwSignal(Slot slot, void *sender) {
    if (!native_signal) native_signal = dlsym(RTLD_NEXT, "EwSignal");
    if (!native_signal) return;
    ++signal_depth;
    native_signal(slot, sender);
    --signal_depth;
    if (signal_depth || !liveview || !pthread_equal(pthread_self(), gui_thread)) return;
    if (system_object && enabled && running && enabled(system_object) == 1 && running(system_object) == 1)
        a5_engineering_refresh(a5_clock_ns(), liveview);
    A5UISceneRequest request;
    if (a5_scene_take(notify, (unsigned)display, &request)) {
        A5UIScene scene = collect_scene();
        a5_ui_scene_publish(&request, (unsigned)display, &scene, get_start_ticks());
    }
}
