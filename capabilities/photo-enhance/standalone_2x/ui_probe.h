#ifndef A5_UI_PROBE_H
#define A5_UI_PROBE_H
#include <stdint.h>
typedef struct {void *liveview,*camera,*panel,*entry,*page,*root;int capture_busy;void *menu_layer,*return_parent;int return_parent_active,return_parent_count;} A5UIProbe;
int a5_ui_probe(const A5UIProbe *state,const char *path);

typedef struct {
    char token[33];
    uint64_t deadline_ns;
} A5UISceneRequest;

typedef struct {
    void *app, *menu_layer, *liveview, *lut_page, *pages, *position;
    void *pages_class, *position_class, *grid_class, *grid_image_class;
    void *shadow_text_class, *auto_text_class;
    uint64_t last_layout_refresh_ns;
    int power_allowed, usb_dialog, photo_aspect, photo_zoom;
} A5UIScene;

__attribute__((visibility("hidden"))) int a5_ui_scene_request(A5UISceneRequest *request,uint64_t deadline_ns);
__attribute__((visibility("hidden"))) void a5_ui_scene_publish(
    const A5UISceneRequest *request, unsigned display,const A5UIScene *scene);
#endif
