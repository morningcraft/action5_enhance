/*
 * Best-effort GUI-side power trace transport.  This header intentionally has
 * no persistent storage, worker, timer, wake lock, SDK call, or retry loop:
 * callers emit only from existing GUI callbacks and a missing collector is a
 * lossy diagnostic condition, never a behaviour change.
 */
#ifndef A5_POWER_TRACE_H
#define A5_POWER_TRACE_H

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define A5_POWER_TRACE_SOCKET "/run/a5-power-trace/events.sock"
#define A5_POWER_TRACE_SCHEMA "a5-power-trace/v1"

static int a5_power_trace_fd = -1;
static uint64_t a5_power_trace_seq;
static uint64_t a5_power_trace_drops;
static int a5_power_trace_last_errno;
static int a5_power_trace_bootid_loaded;
static char a5_power_trace_bootid[64] = "unavailable";

static uint64_t a5_power_trace_clock_ns(clockid_t clock_id) {
    struct timespec ts;
    if (clock_gettime(clock_id, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void a5_power_trace_load_bootid(void) {
    if (a5_power_trace_bootid_loaded) return;
    a5_power_trace_bootid_loaded = 1;
    int fd = open("/proc/sys/kernel/random/boot_id", O_RDONLY | O_CLOEXEC);
    if (fd < 0) return;
    ssize_t used = read(fd, a5_power_trace_bootid, sizeof(a5_power_trace_bootid) - 1);
    (void)close(fd);
    if (used <= 0) {
        snprintf(a5_power_trace_bootid, sizeof(a5_power_trace_bootid), "%s", "unavailable");
        return;
    }
    while (used > 0 && (a5_power_trace_bootid[used - 1] == '\n' || a5_power_trace_bootid[used - 1] == '\r')) --used;
    a5_power_trace_bootid[used] = '\0';
}

static int a5_power_trace_socket(void) {
    if (a5_power_trace_fd >= 0) return a5_power_trace_fd;
    int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    a5_power_trace_fd = fd;
    return fd;
}

/* event/reason/action are compile-time literals owned by gui_hook.c. */
static void a5_power_trace_emit(const char *event, const char *reason, const char *action,
                                int display_id, int screen0, int screen1, int device_enable,
                                int device_running, int power_pre,
                                int power_processing, int power_done, int prev_device_enable,
                                int prev_device_running, int prev_power_pre,
                                int prev_power_processing, int prev_power_done) {
    int caller_errno = errno;
    a5_power_trace_load_bootid();
    char line[1900];
    uint64_t seq = ++a5_power_trace_seq;
    int len = snprintf(line, sizeof(line),
        "{\"schema\":\"%s\",\"source\":\"gui_hook\",\"event\":\"%s\","
        "\"realtime_ns\":%llu,\"monotonic_ns\":%llu,\"boottime_ns\":%llu,"
        "\"pid\":%ld,\"seq\":%llu,\"drop_count\":%llu,\"bootid\":\"%s\","
        "\"display_id\":%d,\"screen0\":%d,\"screen1\":%d,\"reason\":\"%s\",\"action\":\"%s\","
        "\"device_enable\":%d,\"device_running\":%d,\"power_pre\":%d,"
        "\"power_processing\":%d,\"power_done\":%d,\"prev_device_enable\":%d,"
        "\"prev_device_running\":%d,\"prev_power_pre\":%d,\"prev_power_processing\":%d,"
        "\"prev_power_done\":%d,\"last_errno\":%d}\n",
        A5_POWER_TRACE_SCHEMA, event, (unsigned long long)a5_power_trace_clock_ns(CLOCK_REALTIME),
        (unsigned long long)a5_power_trace_clock_ns(CLOCK_MONOTONIC),
        (unsigned long long)a5_power_trace_clock_ns(CLOCK_BOOTTIME), (long)getpid(),
        (unsigned long long)seq, (unsigned long long)a5_power_trace_drops, a5_power_trace_bootid,
        display_id, screen0, screen1, reason, action, device_enable, device_running, power_pre,
        power_processing, power_done, prev_device_enable, prev_device_running, prev_power_pre,
        prev_power_processing, prev_power_done, a5_power_trace_last_errno);
    if (len < 0 || (size_t)len >= sizeof(line)) {
        ++a5_power_trace_drops;
        a5_power_trace_last_errno = EMSGSIZE;
        errno = caller_errno;
        return;
    }
    int fd = a5_power_trace_socket();
    if (fd >= 0) {
        struct sockaddr_un addr;
        memset(&addr, 0, sizeof(addr));
        addr.sun_family = AF_UNIX;
        snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", A5_POWER_TRACE_SOCKET);
        if (sendto(fd, line, (size_t)len, MSG_DONTWAIT | MSG_NOSIGNAL,
                   (const struct sockaddr *)&addr, sizeof(addr)) == len) {
            errno = caller_errno;
            return;
        }
    }
    a5_power_trace_last_errno = errno;
    ++a5_power_trace_drops;
    errno = caller_errno;
}

#endif
