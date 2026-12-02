#include "scene.h"
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    unsigned display = (unsigned)atoi(argv[1]);
    A5SceneNotify *notify = a5_scene_map(A5_RUN);
    if (!notify) return 3;
    A5UISceneRequest request;
    struct timespec interval = {.tv_nsec = 1000000};
    uint64_t deadline = a5_clock_ns() + 3000000000ULL;
    while (a5_clock_ns() < deadline) {
        if (a5_scene_take(notify, display, &request)) {
            A5UIScene scene = {.power_allowed = 1, .usb_dialog = -1,
                               .photo_aspect = -1, .photo_zoom = -1};
            a5_ui_scene_publish(&request, display, &scene, 1);
            munmap(notify, sizeof(*notify));
            return 0;
        }
        nanosleep(&interval, NULL);
    }
    munmap(notify, sizeof(*notify));
    return 4;
}
