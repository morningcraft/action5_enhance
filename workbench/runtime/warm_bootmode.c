/* One process-bound startup lease for explicit, same-kernel GUI reloads. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifndef CLOCK_BOOTTIME
#define CLOCK_BOOTTIME CLOCK_MONOTONIC
#endif

#define MAX_LEASE_NS 25000000000ULL
static int initialized, admitted, reported;
static uint64_t valid_until;
static ssize_t (*native_read)(int,void *,size_t);
static uintptr_t boot_query;

static int field_token(const char *value, size_t size) {
    if (!value || strlen(value) != size) return 0;
    for (size_t i=0;i<size;i++)
        if (!((value[i]>='0'&&value[i]<='9') || (value[i]>='a'&&value[i]<='f'))) return 0;
    return 1;
}

int a5_warm_admit(const char *lease_boot, const char *current_boot, const char *token,
                 const char *expected_token, uint64_t deadline, uint64_t now,
                 unsigned pid, unsigned current_pid, uint64_t ticks, uint64_t current_ticks,
                 unsigned display, unsigned current_display) {
    return lease_boot && current_boot && !strcmp(lease_boot,current_boot) &&
        field_token(token,32) && expected_token && !strcmp(token,expected_token) &&
        now && deadline>now && deadline-now<=MAX_LEASE_NS && pid==current_pid &&
        pid>1 && ticks && ticks==current_ticks && display==current_display && display<2;
}

int a5_warm_mode(int raw, int allowed, uint64_t deadline, uint64_t now) {
    int8_t mode=(int8_t)raw;
    return allowed && now && now<deadline && (mode==1 || mode==8) ? 0 : raw;
}

static uint64_t boot_ns(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME,&now)) return 0;
    return (uint64_t)now.tv_sec*1000000000ULL+(uint64_t)now.tv_nsec;
}

static uint64_t start_ticks(void) {
    FILE *stream=fopen("/proc/self/stat","r");
    char line[1024];
    if (!stream) return 0;
    char *ok=fgets(line,sizeof(line),stream);
    fclose(stream);
    char *field=ok?strrchr(line,')'):NULL;
    if (!field) return 0;
    char *save=NULL;
    field=strtok_r(field+1," ",&save);
    for (unsigned i=3;i<22&&field;i++) field=strtok_r(NULL," ",&save);
    if (!field) return 0;
    char *end=NULL;
    errno=0;
    uint64_t ticks=strtoull(field,&end,10);
    return errno || *end ? 0 : ticks;
}

static void initialize(void) {
    if (initialized) return;
    initialized=1;
    native_read=dlsym(RTLD_NEXT,"read");
    boot_query=(uintptr_t)dlsym(RTLD_DEFAULT,"gui_get_bootmode");
    const char *path=getenv("A5_WARM_GUI_LEASE");
    const char *token=getenv("A5_WARM_GUI_TOKEN");
    if (!path || strncmp(path,"/run/a5-warm-reload/",20) || strstr(path,"..") ||
            !field_token(token,32) || geteuid()!=0) return;
    char exe[256],current_boot[64]={0};
    ssize_t length=readlink("/proc/self/exe",exe,sizeof(exe)-1);
    if (length<0 || length==(ssize_t)sizeof(exe)-1) return;
    exe[length]=0;
    unsigned display;
    if (!strcmp(exe,"/usr/bin/dji_gui_on_disp0")) display=0;
    else return;
    FILE *boot=fopen("/proc/sys/kernel/random/boot_id","r");
    if (!boot) return;
    if (!fgets(current_boot,sizeof(current_boot),boot)) current_boot[0]=0;
    fclose(boot);
    current_boot[strcspn(current_boot,"\r\n")]=0;
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if (fd<0) return;
    struct stat st;
    char line[256]={0},magic[24],lease_boot[64],lease_token[40],extra;
    unsigned pid=0,role=99;
    unsigned long long deadline=0,ticks=0;
    int safe=fstat(fd,&st)==0 && S_ISREG(st.st_mode) && st.st_uid==0 &&
        (st.st_mode&07777)==0600 && st.st_size>0 && st.st_size<(off_t)sizeof(line);
    ssize_t size=safe?read(fd,line,sizeof(line)-1):-1;
    close(fd);
    if (size<=0 || sscanf(line,"%23s %63s %39s %llu %u %llu %u %c",
        magic,lease_boot,lease_token,&deadline,&pid,&ticks,&role,&extra)!=7 ||
        strcmp(magic,"A5_WARM_GUI1")) return;
    valid_until=deadline;
    admitted=a5_warm_admit(lease_boot,current_boot,lease_token,token,deadline,boot_ns(),
                          pid,(unsigned)getpid(),ticks,start_ticks(),role,display);
}

/* The profile's native query is defined in the executable, so only its
 * imported read() of this exact kernel node is interposed. Front GUI receives
 * the resulting normal boot state through the original inter-GUI channel. */
int a5_warm_read_allowed(int allowed, uint64_t deadline, uint64_t now,
                         const char *path, uintptr_t caller, uintptr_t query) {
    return allowed && now && now<deadline && path && query &&
        caller>query && caller<query+476 &&
        !strcmp(path,"/sys/devices/platform/soc/soc:bootmode/bootmode");
}

__attribute__((visibility("default"))) ssize_t read(int fd, void *buffer, size_t size) {
    int original_errno=errno;
    initialize();
    errno=original_errno;
    if (!native_read) { errno=ENOSYS; return -1; }
    ssize_t result=native_read(fd,buffer,size);
    int native_errno=errno;
    uintptr_t caller=(uintptr_t)__builtin_extract_return_addr(__builtin_return_address(0));
    if (result==1 && size==1 && admitted && !reported &&
            boot_query && caller>boot_query && caller<boot_query+476) {
        char link[64],path[256];
        (void)snprintf(link,sizeof(link),"/proc/self/fd/%d",fd);
        ssize_t length=readlink(link,path,sizeof(path)-1);
        if (length>0 && length<(ssize_t)sizeof(path)-1) {
            path[length]=0;
            uint64_t now=boot_ns();
            if (a5_warm_read_allowed(admitted,valid_until,now,path,caller,boot_query)) {
                unsigned char *value=buffer;
                int raw=(int)*value-'0';
                int effective=a5_warm_mode(raw,admitted,valid_until,now);
                if (raw==1 || raw==8) *value=(unsigned char)('0'+effective);
                const char *ack=getenv("A5_WARM_GUI_ACK");
                if (ack && !strncmp(ack,"/run/a5-warm-reload/",20) && !strstr(ack,"..")) {
                    int receipt=open(ack,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600);
                    if (receipt>=0) {
                        char text[128];
                        int n=snprintf(text,sizeof(text),"%ld %llu %d %d\n",(long)getpid(),
                                      (unsigned long long)start_ticks(),raw,effective);
                        if (n>0) (void)write(receipt,text,(size_t)n);
                        close(receipt);
                    }
                }
                reported=1;
                admitted=0; /* Consume exactly one startup read. */
            }
        }
    }
    errno=native_errno;
    return result;
}
