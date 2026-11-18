#define _GNU_SOURCE
#include "engineering_gate.h"
#include <dlfcn.h>
#include <fcntl.h>
#include <stddef.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef A5_DEVTOOLS_SETTING
#define A5_DEVTOOLS_SETTING "/data/local/a5-2x/devtools-ui/show-engineering-ui"
#endif

static void *debug_class, *debug_model, *advanced_descriptor, *advanced_class;
static void *(*get_auto_object)(void *, void *);
static void (*native_debug_refresh)(void *);
static uint32_t (*get_debug_flag)(void *);
static uint64_t retry_after, retry_until;
static int synchronized;

static int enabled(void) {
    int fd = open(A5_DEVTOOLS_SETTING, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return 0;
    struct stat info;
    char value[3];
    int permitted = fstat(fd, &info) == 0 && S_ISREG(info.st_mode) &&
        info.st_uid == geteuid() && !(info.st_mode & 022) && info.st_size == 2 &&
        read(fd, value, sizeof(value)) == 2 && value[0] == '1' && value[1] == '\n';
    close(fd);
    return permitted;
}

static void record_debug_model(void *object) {
    void *type;
    memcpy(&type, (char *)object + 0x18, sizeof(type));
    if (debug_class && type == debug_class) {
        if (debug_model != object) {
            debug_model = object;
            synchronized = 0;
            retry_after = retry_until = 0;
        }
    }
}

static void sync_factory_debug(uint64_t now) {
    if (synchronized || !debug_model || !native_debug_refresh || !get_debug_flag ||
            !get_auto_object || !advanced_descriptor || !advanced_class) return;
    if (!retry_after) {
        retry_after = now + 2500000000ULL;
        retry_until = now + 120000000000ULL;
    }
    if (now < retry_after || now > retry_until) return;
    retry_after = now + 1000000000ULL;
    void *advanced = get_auto_object(advanced_descriptor, advanced_class);
    if (!advanced || *(uint8_t *)((char *)advanced + 0x20) != 1) return;
    uint32_t flag = get_debug_flag(debug_model);
    if (flag == 1) {
        native_debug_refresh(debug_model);
        flag = get_debug_flag(debug_model);
    }
    synchronized = flag == 2;
}

__attribute__((visibility("default")))
const A5EngineeringControls *a5_devtools_controls(void) {
    debug_class = dlsym(RTLD_DEFAULT, "__vmt_ArchwayDebugModel");
    advanced_descriptor = dlsym(RTLD_DEFAULT, "DeviceTestgAdvanced");
    advanced_class = dlsym(RTLD_DEFAULT, "__vmt_DeviceTestAdvanced");
    get_auto_object = dlsym(RTLD_DEFAULT, "EwGetAutoObject");
    native_debug_refresh = dlsym(RTLD_DEFAULT, "ArchwayDebugModel_onDebugMode");
    get_debug_flag = dlsym(RTLD_DEFAULT, "ArchwayDebugModel_OnGetDebugFlag");
    static const A5EngineeringControls controls = {1, enabled, record_debug_model, sync_factory_debug};
    return &controls;
}
