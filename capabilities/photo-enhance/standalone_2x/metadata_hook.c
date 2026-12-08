/*
 * Bounded, in-process dimension and zoom metadata correction for the
 * return path.  This deliberately does not know about zoom state, SQLite, or
 * media files: it only joins a returned processed JPEG to the writer's own
 * staging bytes, then lets the stock writer commit its normal transaction.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#include "jpeg_packet.h"
#include "photo_features.h"
#include "photo_geometry.h"
#include "dng_preview_metadata.h"
#include "photo_lut_metadata.h"
#include "runtime.h"

#define META_FLAG "/run/a5-2x/metadata-enabled"
#define META_LOG  "/run/a5-2x/metadata.log"
#define MAX_PACKET (128U * 1024U * 1024U)
#define SLOT_COUNT 8
#define SLOT_TTL_NS (15ULL * 1000000000ULL)

typedef int (*TiffFn)(void *, uint8_t *, uint32_t, uint32_t *);
typedef int (*ExportFn)(void *, const char *, void *);
typedef int (*XmpFn)(void *, uint32_t, uint8_t *, uint32_t);

typedef struct {
    int used, tiff_ready;
    void *writer;
    uint64_t token, core_hash, generation, born_ns;
    size_t core_len;
    A5PhotoCrop crop;
    unsigned width, height;
    char filename[256];
    char lut_description[160];
} Slot;

static _Thread_local struct {
    void *writer;
    uint64_t token;
    char filename[256], description[160];
} pending_xmp;

static Slot slots[SLOT_COUNT];
static pthread_mutex_t slots_lock = PTHREAD_MUTEX_INITIALIZER;
static uint64_t next_generation;

static uint64_t mono_ns(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}
static void logline(const char *fmt, ...) {
    FILE *f = fopen(META_LOG, "a"); if (!f) return;
    struct timespec t; clock_gettime(CLOCK_REALTIME, &t);
    fprintf(f, "%ld.%03ld ", (long)t.tv_sec, t.tv_nsec / 1000000);
    va_list ap; va_start(ap, fmt); vfprintf(f, fmt, ap); va_end(ap);
    fputc('\n', f); fclose(f);
}
static int enabled(void) { return access(META_FLAG, F_OK) == 0; }
static int readmem(const void *source, void *out, size_t n) {
#ifdef __linux__
    struct iovec local = {out, n}, remote = {(void *)source, n};
    return source && process_vm_readv(getpid(), &local, 1, &remote, 1, 0) == (ssize_t)n;
#else
    /* Only the explicit host layout selftest uses ordinary allocated memory. */
#ifdef A5_METADATA_TEST
    if (!source) return 0; memcpy(out, source, n); return 1;
#else
    (void)source; (void)out; (void)n; return 0;
#endif
#endif
}
static void fnv_add(uint64_t *h, const unsigned char *p, size_t n) {
    for (size_t i = 0; i < n; i++) { *h ^= p[i]; *h *= 1099511628211ULL; }
}
/* Canonical writer association: APP0..APP15 and COM are allowed to change on
 * the stock save path.  SOI, every other header, then SOS through its first
 * main EOI are fingerprinted.  This is an association fingerprint, not crypto. */
static int jpeg_core(const unsigned char *p, size_t n, size_t *core_len, uint64_t *hash, unsigned *w, unsigned *h) {
    if (!p || n < 16 || p[0] != 0xff || p[1] != 0xd8) return 0;
    uint64_t out = 1469598103934665603ULL; size_t outn=2, at=2; int sof=0;
    fnv_add(&out,p,2);
    while (at + 2 <= n) {
        size_t start=at; if(p[at++]!=0xff)return 0; while(at<n&&p[at]==0xff)at++;
        if(at>=n)return 0; unsigned marker=p[at++];
        if(marker==0xd9)return 0;
        if(marker==1||(marker>=0xd0&&marker<=0xd7)) { fnv_add(&out,p+start,at-start);outn+=at-start;continue; }
        if(at+2>n)return 0; size_t len=((size_t)p[at]<<8)|p[at+1];
        if(len<2||len>n-at)return 0; size_t end=at+len;
        if(marker==0xc0||marker==0xc2) { if(len<8||p[at+2]!=8)return 0; *h=((unsigned)p[at+3]<<8)|p[at+4];*w=((unsigned)p[at+5]<<8)|p[at+6];sof=1; }
        if(marker==0xda) {
            if(!sof)return 0; fnv_add(&out,p+start,end-start);outn+=end-start;
            size_t e=end; while(e+1<n && !(p[e]==0xff&&p[e+1]==0xd9))e++;
            if(e+1>=n)return 0; fnv_add(&out,p+end,e+2-end);outn+=e+2-end;
            *core_len=outn;*hash=out;return 1;
        }
        if(!(marker>=0xe0&&marker<=0xef) && marker!=0xfe) { fnv_add(&out,p+start,end-start);outn+=end-start; }
        at=end;
    }
    return 0;
}
static void first16(const unsigned char *p,size_t n,char out[33]) {
    size_t m=n<16?n:16; for(size_t i=0;i<m;i++)sprintf(out+i*2,"%02x",p[i]); out[m*2]=0;
}
static int main_from_staging(void *writer, unsigned char **owned, size_t *n) {
    /* d3d0 receives writer+0xb28: this is an inline staging structure, not
     * a pointer field.  The two lengths are u32; widening them joins fields. */
    uintptr_t staging = (uintptr_t)writer + 0xb28, plane = 0;
    uint32_t total = 0, plane_size = 0; uint16_t planes = 0;
    *owned = NULL; *n = 0;
    if (!writer ||
        !readmem((void *)(staging + 8), &total, sizeof(total)) ||
        !readmem((void *)(staging + 0x10), &plane_size, sizeof(plane_size)) ||
        !readmem((void *)(staging + 0x20), &plane, sizeof(plane)) ||
        !readmem((void *)(staging + 0x38), &planes, sizeof(planes)) ||
        planes < 1 || !plane || !total || !plane_size || total > MAX_PACKET || plane_size > MAX_PACKET)
        return 0;
    size_t bytes = (size_t)(plane_size < total ? plane_size : total);
    if(bytes<16)return 0;
    unsigned char *p = malloc(bytes); if (!p || !readmem((void *)plane, p, bytes)) { free(p); return 0; }
    if (p[0] == 0xff && p[1] == 0xd8) { *owned = p; *n = bytes; return 1; }
    A5JpegPart part[3];
    if (a5_packet_parse(p, bytes, part) || !part[0].data || !part[0].size) { free(p); return 0; }
    unsigned char *main = malloc(part[0].size);
    if (!main) { free(p); return 0; }
    memcpy(main, part[0].data, part[0].size); free(p); *owned = main; *n = part[0].size; return 1;
}
static int writer_filename(void *writer, char out[256]) {
    char tmp[256];
    if (!readmem((char *)writer + 0xbe8, tmp, sizeof(tmp))) return 0;
    size_t n = strnlen(tmp, sizeof(tmp));
    if (!n || n == sizeof(tmp)) return 0;
    memcpy(out, tmp, n + 1); return 1;
}
static void expire_locked(uint64_t now) {
    for (unsigned i = 0; i < SLOT_COUNT; i++) if (slots[i].used && now - slots[i].born_ns > SLOT_TTL_NS) {
        logline("META_EXPIRE gen=%llu token=%llu", (unsigned long long)slots[i].generation,
                (unsigned long long)slots[i].token); slots[i].used = 0;
    }
}
/* Associate only a successfully assembled returned JPEG with the stock writer. */
int a5_processed_register_result(uint64_t token, const unsigned char *jpeg, size_t n,
                                 A5PhotoCrop crop, unsigned width, unsigned height,
                                 const char *description) {
    unsigned w = 0, h = 0; size_t core_len=0; uint64_t core_hash=0;
    A5Nv12Window window=a5_photo_geometry(crop).window;
    if ((crop==A5_PHOTO_FULL&&!description)||
        (crop!=A5_PHOTO_FULL&&(width!=window.width||height!=window.height))||
        (description&&strnlen(description,sizeof(slots[0].lut_description))==sizeof(slots[0].lut_description))||
        !jpeg||n<16||n>MAX_PACKET||!jpeg_core(jpeg,n,&core_len,&core_hash,&w,&h)||w!=width||h!=height) {
        logline("META_REGISTER_REJECT token=%llu invalid_processed", (unsigned long long)token); return 0;
    }
    uint64_t now = mono_ns(); pthread_mutex_lock(&slots_lock); expire_locked(now);
    unsigned pick = SLOT_COUNT;
    for (unsigned i = 0; i < SLOT_COUNT; i++) if (!slots[i].used) { pick = i; break; }
    if (pick == SLOT_COUNT) { pthread_mutex_unlock(&slots_lock); logline("META_REGISTER_DROP token=%llu full", (unsigned long long)token); return 0; }
    slots[pick] = (Slot){.used=1,.token=token,.core_hash=core_hash,.core_len=core_len,
        .generation=++next_generation,.born_ns=now,.crop=crop,.width=w,.height=h};
    if(description)memcpy(slots[pick].lut_description,description,strlen(description)+1);
    logline("META_REGISTER gen=%llu token=%llu bytes=%zu core_len=%zu core_fnv=%016llx", (unsigned long long)slots[pick].generation,
            (unsigned long long)token,n,core_len,(unsigned long long)core_hash);
    pthread_mutex_unlock(&slots_lock);
    return 1;
}
int a5_processed_register(uint64_t token, const unsigned char *jpeg, size_t n, A5PhotoCrop crop) {
    A5Nv12Window window=a5_photo_geometry(crop).window;
    return a5_processed_register_result(token,jpeg,n,crop,window.width,window.height,NULL);
}
static void *resolve_symbol(const char *symbol, const char *soname) {
    void *p = dlsym(RTLD_NEXT, symbol); if (p) return p;
    void *h = dlopen(soname, RTLD_NOW | RTLD_NOLOAD); return h ? dlsym(h, symbol) : NULL;
}

#ifdef __linux__
/* 10.00.16.13 creates the same-shot THM and SCR while saving JPEG, before
 * opening its DNG. Read their SOF prefixes in the writer's call context,
 * then adjust the two preview IFDs before the original muxer writes them. */
#define DNG_WRITER "libdcam_dng_file_writer.so"
#define DNG_MUXER "libdcam_muxer.so"
#define DNG_MAX_TIFF_HEADER (1024U * 1024U)
#define DNG_JPEG_PREFIX 2048U

typedef int (*DngCreateFn)(void *);
typedef int (*DngSaveFn)(void *, const char *, uint32_t, void *, void *);
typedef struct {
    uint8_t thumb[DNG_JPEG_PREFIX], screen[DNG_JPEG_PREFIX];
    size_t thumb_size, screen_size;
} DngPreviews;
static pthread_once_t dng_init_once = PTHREAD_ONCE_INIT;
static pthread_once_t dng_save_init_once = PTHREAD_ONCE_INIT;
static DngCreateFn dng_create_real;
static DngSaveFn dng_save_real;
static int dng_abi_matches;
static _Thread_local const DngPreviews *dng_previews;

static void bind_dng_writer(void) {
    /* Both the writer's local definition (0x14ad0) and the global muxer
     * definition (0x62d60) have the same five field-access instructions. */
    static const uint8_t expected[] = {
        0x5f,0x24,0x03,0xd5, 0x00,0x20,0x40,0xa9, 0x01,0x91,0x40,0xf9,
        0x03,0x21,0x04,0x91, 0x02,0x29,0x41,0xb9,
    };
    void *real = resolve_symbol("dng_muxer_create_tiff", DNG_WRITER);
    Dl_info info = {0};
    uint8_t actual[sizeof(expected)];
    dng_create_real = (DngCreateFn)real;
    if (!real || !dladdr(real, &info) || !info.dli_fname) return;
    const char *slash = strrchr(info.dli_fname, '/');
    const char *filename = slash ? slash + 1 : info.dli_fname;
    dng_abi_matches = (!strcmp(filename, DNG_WRITER) || !strcmp(filename, DNG_MUXER)) &&
        readmem(real, actual, sizeof(actual)) && !memcmp(actual, expected, sizeof(actual));
    if (!dng_abi_matches)
        logline("DNG_PREVIEW_ABI file=%s offset=%#lx", info.dli_fname,
                (unsigned long)((uintptr_t)real - (uintptr_t)info.dli_fbase));
}

static void bind_dng_save(void) {
    dng_save_real = (DngSaveFn)resolve_symbol("cam_write_dng_file", DNG_WRITER);
}

static size_t dng_read_prefix(const char *path, uint8_t out[DNG_JPEG_PREFIX]) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return 0;
    struct stat st;
    ssize_t got = 0;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode)) got = read(fd, out, DNG_JPEG_PREFIX);
    close(fd);
    return got > 0 ? (size_t)got : 0;
}

static int dng_read_previews(const char *name, DngPreviews *out) {
    if (!name) return 0;
    const char *path = strstr(name, "/DCIM/DJI_");
    if (!path) return 0;
    size_t volume = (size_t)(path - name);
    if (!((volume == strlen("/mnt/media_rw/emulated") && !strncmp(name, "/mnt/media_rw/emulated", volume)) ||
          (volume == strlen("/mnt/media_rw/sd") && !strncmp(name, "/mnt/media_rw/sd", volume)))) return 0;
    path += strlen("/DCIM/");
    const char *dot = strrchr(path, '.');
    const char *separator = strchr(path, '/');
    if (!dot || strcmp(dot, ".DNG") || !separator || separator >= dot ||
        strchr(separator + 1, '/') || strstr(path, "..") || (size_t)(dot - path) > 150U) return 0;
    char sidecar[256];
    int n = snprintf(sidecar, sizeof(sidecar), "%.*s/MISC/THM/%.*s.THM",
                     (int)volume, name, (int)(dot - path), path);
    if (n < 4 || (size_t)n >= sizeof(sidecar)) return 0;
    out->thumb_size = dng_read_prefix(sidecar, out->thumb);
    memcpy(sidecar + n - 3, "SCR", 3);
    out->screen_size = dng_read_prefix(sidecar, out->screen);
    return out->thumb_size && out->screen_size;
}

static void crop_dng_2x(const char *name) {
    if (!name || !a5_photo_feature(A5_FEATURE_JPEG_RAW) ||
        !a5_photo_feature(A5_FEATURE_ZOOM) || a5_zoom() != 2 ||
        a5_photo_aspect() != A5_PHOTO_FULL) return;
    pid_t pid;
    char *argv[] = {"/usr/bin/python3", A5_HOME "/encode_frame.py", "--crop-dng", (char *)name, NULL};
    char *envp[] = {"PATH=/usr/bin:/bin", "HOME=/tmp", "LD_LIBRARY_PATH=/usr/lib:/lib", NULL};
    if (posix_spawn(&pid, argv[0], NULL, NULL, argv, envp)) {
        logline("DNG_CROP_2X spawn_failed path=%s", name);
        return;
    }
    int status = -1;
    if (waitpid(pid, &status, 0) < 0) {
        logline("DNG_CROP_2X wait_failed path=%s", name);
        return;
    }
    logline("DNG_CROP_2X result=%d path=%s", status, name);
}

int cam_write_dng_file(void *writer, const char *name, uint32_t flags, void *capture, void *metadata) {
    pthread_once(&dng_save_init_once, bind_dng_save);
    if (!dng_save_real || dng_save_real == cam_write_dng_file) return -1;
    const DngPreviews *previous = dng_previews;
    DngPreviews previews;
    dng_previews = a5_photo_feature(A5_FEATURE_JPEG_RAW) && enabled() &&
        dng_read_previews(name, &previews) ? &previews : NULL;
    int rc = dng_save_real(writer, name, flags, capture, metadata);
    dng_previews = previous;
    if (rc == 0) crop_dng_2x(name);
    return rc;
}

int dng_muxer_create_tiff(void *muxer) {
    pthread_once(&dng_init_once, bind_dng_writer);
    if (!dng_create_real || dng_create_real == dng_muxer_create_tiff) return -1;
    int rc = dng_create_real(muxer);
    if (rc || !muxer || !a5_photo_feature(A5_FEATURE_JPEG_RAW) || !enabled()) return rc;
    if (!dng_abi_matches) { logline("DNG_PREVIEW_SKIP writer_abi"); return rc; }

    uint8_t *state, *header;
    uint32_t size, capacity;
    if (!readmem((uint8_t *)muxer + 8, &state, sizeof(state)) || !state ||
        !readmem(state + 0x120, &header, sizeof(header)) || !header ||
        !readmem(state + 0x108, &size, sizeof(size)) ||
        !readmem(state + 0x128, &capacity, sizeof(capacity)) ||
        size < 8 || size > capacity || size > DNG_MAX_TIFF_HEADER) {
        logline("DNG_PREVIEW_SKIP tiff_header");
        return rc;
    }
    if (!dng_previews) { logline("DNG_PREVIEW_SKIP paired_sidecars"); return rc; }
    int changed = a5_dng_fix_preview_dimensions(header, size, dng_previews->thumb, dng_previews->thumb_size,
                                                dng_previews->screen, dng_previews->screen_size);
    logline("DNG_PREVIEW_DIMENSIONS result=%d header_bytes=%u", changed, size);
    return rc;
}
#endif

static int scalar16(const unsigned char *p, int le) { return le ? p[0] | (p[1]<<8) : (p[0]<<8) | p[1]; }
static uint32_t scalar32(const unsigned char *p, int le) {
    return le ? (uint32_t)p[0]|((uint32_t)p[1]<<8)|((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24) :
        ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3];
}
static void put16(unsigned char *p, uint16_t v, int le) { if (le) {p[0]=v;p[1]=v>>8;} else {p[0]=v>>8;p[1]=v;} }
static void put32(unsigned char *p, uint32_t v, int le) { if (le) {p[0]=v;p[1]=v>>8;p[2]=v>>16;p[3]=v>>24;} else {p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;} }
/* Parse only local offsets inside this TIFF.  Copy back occurs only if every
 * required field was found and typed as expected, so partial metadata writes
 * cannot escape on malformed maker data.  A405 is an inline SHORT, so this
 * remains an in-place value update and never changes the TIFF layout. */
static int patch_tiff(const uint8_t *src, size_t n, uint8_t *dst, A5PhotoCrop crop) {
    A5Nv12Window window=a5_photo_geometry(crop).window;
    if(crop==A5_PHOTO_FULL||!window.width)return 0;
    int zoom=a5_photo_is_2x(crop);
    if (n < 8 || !((src[0]=='I'&&src[1]=='I') || (src[0]=='M'&&src[1]=='M'))) return 0;
    int le = src[0] == 'I'; if (scalar16(src+2,le) != 42) return 0;
    uint32_t root = scalar32(src+4,le); if (root > n-2) return 0;
    uint32_t exif = 0; size_t edits[4] = {0}; int got[4] = {0};
    for (int pass=0; pass<2; pass++) {
        uint32_t off = pass ? exif : root; if (!off || off > n-2) return 0;
        uint16_t count = scalar16(src+off,le); if (count > 2048 || (size_t)off+2+(size_t)count*12 > n) return 0;
        for (uint16_t i=0;i<count;i++) { unsigned char *e = dst+off+2+(size_t)i*12; const unsigned char *s = src+off+2+(size_t)i*12;
            uint16_t tag=scalar16(s,le), kind=scalar16(s+2,le); uint32_t cnt=scalar32(s+4,le), val=scalar32(s+8,le);
            if (!pass && tag==0x8769) { if(kind!=4||cnt!=1||val>n-2) return 0; exif=val; }
            if (pass && (tag==0xa002 || tag==0xa003)) { if ((kind!=3&&kind!=4)||cnt!=1) return 0; edits[tag==0xa002?0:1]=(size_t)(e-dst+8); got[tag==0xa002?0:1]=kind; }
            if (pass && zoom && tag==0xa404) { if(kind!=5||cnt!=1||val>n-8) return 0; edits[2]=val; got[2]=1; }
            if (pass && zoom && tag==0xa405) { if(kind!=3||cnt!=1) return 0; edits[3]=(size_t)(e-dst+8); got[3]=1; }
        }
        if (!pass && !exif) return 0;
    }
    if (!got[0]||!got[1]||(zoom&&(!got[2]||!got[3]))) return 0;
    /* Make changes in a private copy. */
    for (int i=0;i<2;i++) {
        uint32_t value=i?window.height:window.width;
        if(got[i]==3)put16(dst+edits[i],(uint16_t)value,le);
        else put32(dst+edits[i],value,le);
    }
    if(zoom) {
        put32(dst+edits[2],2,le); put32(dst+edits[2]+4,1,le);
        put16(dst+edits[3],24,le);
    }
    return 1;
}
int exif_muxer_create_tiff(void *writer, uint8_t *dst, uint32_t capacity, uint32_t *size) {
    pending_xmp.writer=NULL;
    TiffFn real = (TiffFn)resolve_symbol("exif_muxer_create_tiff", "libdcam_jpeg_file_writer.so");
    if (!real || real == exif_muxer_create_tiff) { logline("META_TIFF_NO_REAL"); return -1; }
    int rc = real(writer,dst,capacity,size); if (rc || !writer || !dst || !size || *size > capacity) return rc;
    unsigned char *main=NULL; size_t bytes=0,core_len=0; unsigned w=0,h=0; uint64_t core_hash=0; char name[256]={0},head[33]={0};
    int stage=main_from_staging(writer,&main,&bytes); int fname=writer_filename(writer,name);
    int core_ok=stage&&jpeg_core(main,bytes,&core_len,&core_hash,&w,&h); if(stage)first16(main,bytes,head);
    uint64_t now=mono_ns(); unsigned pick=SLOT_COUNT, matches=0;
    pthread_mutex_lock(&slots_lock); expire_locked(now);
    for(unsigned i=0;i<SLOT_COUNT;i++) if(slots[i].used && slots[i].writer==NULL && core_ok && core_len==slots[i].core_len && core_hash==slots[i].core_hash) {
        if(w!=slots[i].width||h!=slots[i].height)continue;
        if(pick==SLOT_COUNT)pick=i;
        matches++;
    }
    if(pick!=SLOT_COUNT) {
        Slot *slot=&slots[pick];
        slot->writer=writer;
        if(fname)memcpy(slot->filename,name,sizeof(name));
        logline("META_TIFF_MATCH gen=%llu token=%llu gate=%d tiff=%u",(unsigned long long)slot->generation,(unsigned long long)slot->token,enabled(),*size);
        if(enabled()&&slot->crop!=A5_PHOTO_FULL&&*size<=MAX_PACKET) {
            uint8_t *copy=malloc(*size);
            if(copy) {
                memcpy(copy,dst,*size);
                if(patch_tiff(dst,*size,copy,slot->crop)){memcpy(dst,copy,*size);slot->tiff_ready=1;}
                else logline("META_TIFF_SKIP malformed_or_missing");
                free(copy);
            }
        }
        if(slot->lut_description[0]&&enabled()&&fname&&matches==1) {
            uint32_t before=*size;
            int wrote=a5_lut_exif_comment(dst,capacity,size,slot->lut_description);
            logline("LUT_META_EXIF token=%llu applied=%d bytes=%u->%u capacity=%u",
                    (unsigned long long)slot->token,wrote,before,*size,capacity);
            if(wrote) {
                pending_xmp.writer=writer;
                pending_xmp.token=slot->token;
                memcpy(pending_xmp.filename,name,sizeof(name));
                memcpy(pending_xmp.description,slot->lut_description,sizeof(pending_xmp.description));
            }
        }
        if(slot->crop==A5_PHOTO_FULL)slot->used=0;
    }
    pthread_mutex_unlock(&slots_lock); free(main);
    if(pick==SLOT_COUNT)logline("META_TIFF_OBSERVE stage=%d filename=%d gate=%d bytes=%zu core_ok=%d core_len=%zu core_fnv=%016llx sof=%ux%u first16=%s",stage,fname,enabled(),bytes,core_ok,core_len,(unsigned long long)core_hash,w,h,head);
    return rc;
}

int DjiXmpBufInfoGet(void *context, uint32_t kind, uint8_t *app1, uint32_t capacity) {
    XmpFn real=(XmpFn)resolve_symbol("DjiXmpBufInfoGet","libdcam_image_file_writer_base.so");
    if(!real||real==DjiXmpBufInfoGet)return -1;
    int rc=real(context,kind,app1,capacity);
    if(rc||!pending_xmp.writer||!app1||capacity!=8192||kind!=0)return rc;
    Dl_info info={0};
    void *caller=__builtin_return_address(0);
    if(!dladdr(caller,&info)||!info.dli_fname)return rc;
    const char *basename=strrchr(info.dli_fname,'/');
    basename=basename?basename+1:info.dli_fname;
    uintptr_t offset=(uintptr_t)caller-(uintptr_t)info.dli_fbase;
    /* 10.00.16.13 has the same pinned JPEG writer in two libraries. */
    if(!((offset==0x8a8c&&!strcmp(basename,"libdcam_jpeg_file_writer.so"))||
         (offset==0x39bac&&!strcmp(basename,"libdcam_muxer.so"))))return rc;
    /* The pinned call stores its destination at writer+0x9c0. This and
     * the filename tie the padded packet to the TIFF from the same JPEG. */
    void *owner=pending_xmp.writer;
    pending_xmp.writer=NULL;
    uint8_t *stock_destination=NULL;
    char filename[256]={0};
    if(!readmem((char *)owner+0x9c0,&stock_destination,sizeof(stock_destination))||stock_destination!=app1||
       !writer_filename(owner,filename)||strcmp(filename,pending_xmp.filename))return rc;
    int wrote=a5_lut_xmp_put_description(app1,capacity,pending_xmp.description);
    logline("LUT_META_XMP token=%llu applied=%d app1_bytes=%u",
            (unsigned long long)pending_xmp.token,wrote,capacity);
    return rc;
}
/* `out` is MiImageInfo.  Its exported 64-byte summary is a separately owned
 * pointer at +0x18, with its size at +0x20; never treat the header as blob. */
static int patch_export_summary(void *out, int do_write, uint32_t *old_w, uint32_t *old_h,A5PhotoCrop crop) {
    uintptr_t blob = 0; uint32_t size = 0; unsigned char local[64];
    if (!out || !readmem((char *)out+0x18,&blob,sizeof(blob)) ||
        !readmem((char *)out+0x20,&size,sizeof(size)) || !blob || size != sizeof(local) ||
        !readmem((void *)blob,local,sizeof(local))) return 0;
    memcpy(old_w,local+36,4); memcpy(old_h,local+40,4);
    A5Nv12Window window=a5_photo_geometry(crop).window;
    unsigned source_w=0,source_h=0;a5_photo_source_size(crop,&source_w,&source_h);
    if(*old_w==window.width&&*old_h==window.height)return 1;
    if(!do_write||*old_w!=source_w||*old_h!=source_h)return 0;
    memcpy((void *)(blob+36),&window.width,4);
    memcpy((void *)(blob+40),&window.height,4);
    return 1;
}
int cam_write_jpeg_export_image_info(void *writer, const char *name, void *out) {
    ExportFn real=(ExportFn)resolve_symbol("cam_write_jpeg_export_image_info", "libdcam_jpeg_file_writer.so");
    if (!real || real == cam_write_jpeg_export_image_info) { logline("META_EXPORT_NO_REAL"); return -1; }
    int rc=real(writer,name,out); if(rc||!writer||!name||!out) return rc;
    uint64_t now=mono_ns(); int changed=0,matched=0;
    pthread_mutex_lock(&slots_lock); expire_locked(now);
    for(unsigned i=0;i<SLOT_COUNT;i++) if(slots[i].used&&slots[i].tiff_ready&&slots[i].writer==writer&&
        slots[i].filename[0]&&!strcmp(slots[i].filename,name)) {
        matched=1;uint32_t before_w=0,before_h=0;
        if (patch_export_summary(out,enabled(),&before_w,&before_h,slots[i].crop)) changed=1;
        else logline("META_EXPORT_SKIP gen=%llu dims=%u,%u gate=%d",(unsigned long long)slots[i].generation,before_w,before_h,enabled());
        logline("META_EXPORT_MATCH gen=%llu changed=%d gate=%d",(unsigned long long)slots[i].generation,changed,enabled()); slots[i].used=0; break;
    }
    pthread_mutex_unlock(&slots_lock);
    if(!matched)logline("META_EXPORT_OBSERVE writer=%p gate=%d",writer,enabled());
    return rc;
}

/* Offline helper: caller supplies a TIFF extracted from a known final JPEG.
 * It proves bounds/required-fields behaviour only; it never touches pixels. */
int a5_metadata_tiff_selftest(const uint8_t *tiff, size_t n) {
    if (!tiff || !n || n>MAX_PACKET) return 2;
    uint8_t *before=malloc(n),*work=malloc(n); if(!before||!work){free(before);free(work);return 3;}
    memcpy(before,tiff,n); memcpy(work,tiff,n); int ok=patch_tiff(before,n,work,A5_PHOTO_2X);
    int rc=ok && !memcmp(before,tiff,n) ? 0 : 4; free(before);free(work); return rc;
}
/* Host-only test seam: expose the completed private TIFF copy so tests can
 * assert exact byte preservation.  Runtime callers never use this symbol. */
int a5_metadata_patch_crop_tiff_for_test(const uint8_t *src, size_t n, uint8_t *dst,A5PhotoCrop crop) {
    if (!src || !dst || !n || n > MAX_PACKET) return 0;
    memcpy(dst, src, n);
    return patch_tiff(src,n,dst,crop);
}
int a5_metadata_patch_tiff_for_test(const uint8_t *src, size_t n, uint8_t *dst) {
    return a5_metadata_patch_crop_tiff_for_test(src,n,dst,A5_PHOTO_2X);
}
int a5_metadata_core_equal_for_test(const unsigned char *a,size_t an,const unsigned char *b,size_t bn) {
    size_t al=0,bl=0; uint64_t ah=0,bh=0; unsigned aw=0,ahgt=0,bw=0,bhgt=0;
    return jpeg_core(a,an,&al,&ah,&aw,&ahgt) && jpeg_core(b,bn,&bl,&bh,&bw,&bhgt) &&
        aw==3648 && ahgt==2736 && bw==3648 && bhgt==2736 && al==bl && ah==bh;
}

/* Host-only ABI canary.  It models the observed inline writer staging and a
 * MiImageInfo header whose summary lives elsewhere; surrounding sentinels
 * must survive.  Compile with -DA5_METADATA_TEST (never enabled on camera). */
int a5_metadata_layout_selftest(void) {
#ifndef A5_METADATA_TEST
    return 90;
#else
    static const unsigned char jpg[] = {0xff,0xd8,0xff,0xc0,0x00,0x0b,0x08,0x0a,0xb0,0x0e,0x40,0x01,0x01,0x11,0x00,0xff,0xda,0x00,0x08,0x01,0x01,0x00,0x00,0x3f,0x00,0x00,0xff,0xd9};
    unsigned char *writer=calloc(1,0xd00), guarded[96]; unsigned char header[48];
    if(!writer) return 1; memset(guarded,0xa5,sizeof(guarded)); memset(header,0x5a,sizeof(header));
    uint32_t length=(uint32_t)sizeof(jpg); uint16_t count=1; uintptr_t ptr=(uintptr_t)jpg;
    memcpy(writer+0xb28+8,&length,4); memcpy(writer+0xb28+0x10,&length,4);
    memcpy(writer+0xb28+0x20,&ptr,8); memcpy(writer+0xb28+0x38,&count,2);
    memcpy(writer+0xbe8,"scope-name.JPG",15);
    unsigned char *owned=NULL; size_t n=0,core_len=0; uint64_t core_hash=0; char name[256]={0}; unsigned w=0,h=0;
    int rc=main_from_staging(writer,&owned,&n)&&n==sizeof(jpg)&&jpeg_core(owned,n,&core_len,&core_hash,&w,&h)&&w==3648&&h==2736&&writer_filename(writer,name)&&!strcmp(name,"scope-name.JPG")?0:2;
    free(owned); if(rc){free(writer);return rc;}
    uint32_t bw=7296,bh=5472,size=64; uintptr_t blob=(uintptr_t)(guarded+16);
    memcpy(guarded+16+36,&bw,4);memcpy(guarded+16+40,&bh,4);memcpy(header+0x18,&blob,8);memcpy(header+0x20,&size,4);
    uint32_t oldw=0,oldh=0;
    if(!patch_export_summary(header,1,&oldw,&oldh,A5_PHOTO_2X)||oldw!=7296||oldh!=5472) rc=3;
    memcpy(&bw,guarded+16+36,4);memcpy(&bh,guarded+16+40,4);
    for(unsigned i=0;i<16;i++) if(guarded[i]!=0xa5||guarded[80+i]!=0xa5)rc=4;
    for(unsigned i=0;i<0x18;i++) if(header[i]!=0x5a)rc=5;
    for(unsigned i=0x24;i<sizeof(header);i++) if(header[i]!=0x5a)rc=6;
    if(bw!=3648||bh!=2736)rc=7;
    pthread_mutex_lock(&slots_lock); memset(slots,0,sizeof(slots)); pthread_mutex_unlock(&slots_lock);
    a5_processed_register(77,jpg,sizeof(jpg),A5_PHOTO_2X);
    pthread_mutex_lock(&slots_lock);
    /* Registration is request-scoped only: no writer/name/TIFF permission yet. */
    if(!slots[0].used||slots[0].token!=77||slots[0].writer||slots[0].tiff_ready||slots[0].filename[0])rc=8;
    memset(slots,0,sizeof(slots)); slots[0].used=1;slots[0].born_ns=mono_ns()-SLOT_TTL_NS-1;
    expire_locked(mono_ns()); if(slots[0].used)rc=9; pthread_mutex_unlock(&slots_lock);
    free(writer); return rc;
#endif
}
