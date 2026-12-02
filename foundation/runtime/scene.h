#ifndef A5_FOUNDATION_SCENE_H
#define A5_FOUNDATION_SCENE_H

#include <stddef.h>
#include <stdint.h>

#ifndef A5_RUN
#define A5_RUN "/run/a5-2x"
#endif

typedef struct {
    uint32_t pending[2];
    uint64_t deadline_ns;
} A5SceneNotify;

typedef struct {
    char token[33];
    uint64_t deadline_ns;
} A5UISceneRequest;

typedef struct {
    void *app, *menu_layer, *liveview, *lut_page, *pages, *position;
    void *pages_class, *position_class, *grid_class, *grid_image_class;
    uint64_t last_layout_refresh_ns;
    int power_allowed, usb_dialog, photo_aspect, photo_zoom;
} A5UIScene;

uint64_t a5_clock_ns(void);
void *a5_scene_pointer(const void *object, size_t offset);
A5SceneNotify *a5_scene_map(const char *runtime);
int a5_scene_take(A5SceneNotify *notify, unsigned display, A5UISceneRequest *request);
int a5_ui_scene_request(A5UISceneRequest *request, uint64_t deadline_ns);
void a5_ui_scene_publish(const A5UISceneRequest *request, unsigned display,
                         const A5UIScene *scene, uint64_t start);

#endif
