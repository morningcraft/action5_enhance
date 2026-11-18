#define _GNU_SOURCE
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "photo_features.h"

#ifndef A5_HOME
#define A5_HOME "/data/local/a5-2x"
#endif

unsigned a5_photo_features = A5_FEATURE_ALL;

static void __attribute__((constructor)) read_photo_features(void) {
    int fd = open(A5_HOME "/photo-features", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return;
    struct stat status;
    char value[4];
    ssize_t size = -1;
    if (fstat(fd, &status) == 0 && S_ISREG(status.st_mode) && status.st_size == 3)
        size = read(fd, value, sizeof(value));
    close(fd);
    if (size != 3 || value[2] != '\n' || value[0] < '0' || value[0] > '3') return;
    unsigned low;
    if (value[1] >= '0' && value[1] <= '9') low = (unsigned)(value[1] - '0');
    else if (value[1] >= 'a' && value[1] <= 'f') low = (unsigned)(value[1] - 'a') + 10;
    else return;
    unsigned selected = (unsigned)(value[0] - '0') * 16 + low;
    if (!(selected & A5_FEATURE_LUT))
        selected &= ~(A5_FEATURE_LUT_PREVIEW | A5_FEATURE_LUT_QUICK_SWITCH);
    a5_photo_features = selected;
}
