/* One-shot read of the active GUI layer on the supported Action 5 Pro DRM layout.
 * The DRM file, exported DMA buffer, and mapping are all opened for reading. */
#define _GNU_SOURCE
#include <drm/drm.h>
#include <drm/drm_fourcc.h>
#include <drm/drm_mode.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define CAPTURE_LIMIT (2U * 1024U * 1024U)

struct display {
    const char *name;
    uint32_t plane, crtc, width, height, buffer_width, buffer_height;
};

/* DSI-1 rear and DSI-2 front, verified with both panels in normal live view. */
static const struct display rear = {"rear", 158, 173, 400, 712, 448, 736};
static const struct display front = {"front", 155, 234, 342, 342, 448, 448};

static const char *read_plane(int card, const struct display *display,
                              uint32_t *buffer_id)
{
    struct drm_mode_get_plane plane = {.plane_id = display->plane};
    if (ioctl(card, DRM_IOCTL_MODE_GETPLANE, &plane) < 0)
        return "could not read the GUI plane";
    if (!plane.fb_id || plane.crtc_id != display->crtc)
        return "GUI plane is inactive or the display route changed";
    *buffer_id = plane.fb_id;
    return NULL;
}

static const char *copy_pixels(int card, const struct display *display,
                               const struct drm_mode_fb_cmd2 *buffer,
                               uint8_t *pixels, int *changed)
{
    if (buffer->width != display->buffer_width || buffer->height != display->buffer_height ||
        buffer->pixel_format != DRM_FORMAT_ARGB8888 || !buffer->handles[0] ||
        !(buffer->flags & DRM_MODE_FB_MODIFIERS) || buffer->modifier[0] != DRM_FORMAT_MOD_LINEAR ||
        buffer->pitches[0] < buffer->width * 4U)
        return "GUI framebuffer geometry or pixel format is unsupported";

    uint64_t length = (uint64_t)buffer->offsets[0] + (uint64_t)buffer->pitches[0] * buffer->height;
    if (length > CAPTURE_LIMIT)
        return "GUI framebuffer exceeds the capture size limit";

    struct drm_prime_handle prime = {.handle = buffer->handles[0], .flags = DRM_CLOEXEC, .fd = -1};
    if (ioctl(card, DRM_IOCTL_PRIME_HANDLE_TO_FD, &prime) < 0)
        return "could not export the GUI framebuffer for reading";

    const char *error = NULL;
    struct stat info;
    if (fstat(prime.fd, &info) < 0 || info.st_size < (off_t)length) {
        error = "GUI framebuffer is smaller than the reported extent";
        goto close_buffer;
    }

    const uint8_t *mapped = mmap(NULL, (size_t)length, PROT_READ, MAP_SHARED, prime.fd, 0);
    if (mapped == MAP_FAILED) {
        error = "could not map the GUI framebuffer for reading";
        goto close_buffer;
    }

    struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_READ | DMA_BUF_SYNC_START};
    if (ioctl(prime.fd, DMA_BUF_IOCTL_SYNC, &sync) < 0) {
        error = "could not synchronize the GUI framebuffer before copying";
        goto unmap_buffer;
    }

    const size_t row_size = display->width * 4U;
    const uint8_t *start = mapped + buffer->offsets[0];
    uint32_t current = 0;
    error = read_plane(card, display, &current);
    if (!error && current == buffer->fb_id) {
        for (uint32_t row = 0; row < display->height; row++)
            memcpy(pixels + row * row_size, start + row * buffer->pitches[0], row_size);
        error = read_plane(card, display, &current);
    }
    if (!error && current != buffer->fb_id) {
        *changed = 1;
        error = "GUI framebuffer changed during capture";
    }

    sync.flags = DMA_BUF_SYNC_READ | DMA_BUF_SYNC_END;
    if (ioctl(prime.fd, DMA_BUF_IOCTL_SYNC, &sync) < 0) {
        *changed = 0;
        error = "could not synchronize the GUI framebuffer after copying";
    }

unmap_buffer:
    munmap((void *)mapped, (size_t)length);
close_buffer:
    close(prime.fd);
    return error;
}

static const char *capture(int card, const struct display *display, uint8_t *pixels)
{
    struct drm_mode_crtc crtc = {.crtc_id = display->crtc};
    if (ioctl(card, DRM_IOCTL_MODE_GETCRTC, &crtc) < 0 || !crtc.mode_valid ||
        crtc.mode.hdisplay != display->width || crtc.mode.vdisplay != display->height)
        return "the requested display is inactive or its mode is unsupported";

    const char *error = NULL;
    for (unsigned attempt = 0; attempt < 3; attempt++) {
        struct drm_mode_fb_cmd2 buffer = {0};
        error = read_plane(card, display, &buffer.fb_id);
        if (error)
            break;
        if (ioctl(card, DRM_IOCTL_MODE_GETFB2, &buffer) < 0) {
            error = "could not read the active GUI framebuffer";
            if (errno == ENOENT)
                continue;
            break;
        }
        int changed = 0;
        error = copy_pixels(card, display, &buffer, pixels, &changed);
        /* GETFB2 gives this file GEM handles. Release them between attempts. */
        for (unsigned i = 0; i < 4; i++) {
            if (!buffer.handles[i])
                continue;
            unsigned previous = 0;
            while (previous < i && buffer.handles[previous] != buffer.handles[i])
                previous++;
            if (previous == i) {
                struct drm_gem_close close_handle = {.handle = buffer.handles[i]};
                (void)ioctl(card, DRM_IOCTL_GEM_CLOSE, &close_handle);
            }
        }
        if (!changed)
            break;
    }
    return error;
}

int main(int argc, char **argv)
{
    const struct display *display = NULL;
    if (argc == 2) {
        if (!strcmp(argv[1], rear.name))
            display = &rear;
        else if (!strcmp(argv[1], front.name))
            display = &front;
    }
    if (!display) {
        fprintf(stderr, "Usage: c5_screen_capture rear|front\n");
        return 2;
    }

    int card = open("/dev/dri/card0", O_RDONLY | O_CLOEXEC);
    if (card < 0) {
        perror("ScreenView could not open the display device for reading");
        return 1;
    }
    size_t length = (size_t)display->width * display->height * 4U;
    uint8_t *pixels = malloc(length);
    const char *error = pixels ? capture(card, display, pixels) : "could not allocate capture memory";
    close(card);
    if (!error) {
        if (printf("A5GUI1 %s %u %u\n", display->name, display->width, display->height) < 0 ||
            fwrite(pixels, 1, length, stdout) != length || fflush(stdout))
            error = "could not transfer the capture";
    }
    free(pixels);
    if (error)
        fprintf(stderr, "ScreenView: %s.\n", error);
    return error ? 1 : 0;
}
