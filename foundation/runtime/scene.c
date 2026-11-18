/* Request validation and geometry readback derived from the rc.27 scene collector. */
#define _GNU_SOURCE
#include "scene.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach/mach.h>
#endif

uint64_t a5_clock_ns(void) {
    struct timespec now;
#ifdef __APPLE__
    if (clock_gettime(CLOCK_UPTIME_RAW, &now) != 0) return 0;
#else
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return 0;
#endif
    return (uint64_t)now.tv_sec * 1000000000ULL + (uint64_t)now.tv_nsec;
}

static int readself(const void *source, void *destination, size_t size) {
    if (!source) return 0;
#ifdef __APPLE__
    vm_size_t read = 0;
    return vm_read_overwrite(mach_task_self(), (vm_address_t)source, size,
                             (vm_address_t)destination, &read) == KERN_SUCCESS && read == size;
#else
    struct iovec local = {destination, size}, remote = {(void *)source, size};
    return process_vm_readv(getpid(), &local, 1, &remote, 1, 0) == (ssize_t)size;
#endif
}

void *a5_scene_pointer(const void *object, size_t offset) {
    void *value = NULL;
    if (object) readself((const char *)object + offset, &value, sizeof(value));
    return value;
}
#define pointer a5_scene_pointer

static uint32_t word(const void *object, size_t offset) {
    uint32_t value = 0;
    if (object) readself((const char *)object + offset, &value, sizeof(value));
    return value;
}

_Static_assert(sizeof(A5SceneNotify) == 16, "scene notification size");

A5SceneNotify *a5_scene_map(const char *runtime) {
    char path[1024];
    if (snprintf(path, sizeof(path), "%s/ui-scene.notify", runtime) >= (int)sizeof(path))
        return NULL;
    int fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return NULL;
    A5SceneNotify *result = NULL;
    struct stat st;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_uid == geteuid() &&
        (st.st_mode & 07777) == 0600 && st.st_size == sizeof(*result)) {
        void *map = mmap(NULL, sizeof(*result), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (map != MAP_FAILED) result = map;
    }
    close(fd);
    return result;
}

int a5_scene_take(A5SceneNotify *notify, unsigned display, A5UISceneRequest *request) {
    if (!notify || display > 1) return 0;
    uint32_t *pending = &notify->pending[display];
    if (!__atomic_load_n(pending, __ATOMIC_RELAXED) ||
        !__atomic_exchange_n(pending, 0, __ATOMIC_ACQUIRE)) return 0;
    uint64_t deadline = __atomic_load_n(&notify->deadline_ns, __ATOMIC_RELAXED);
    return a5_clock_ns() < deadline && a5_ui_scene_request(request, deadline);
}

#define A5_SCENE_REQUEST A5_RUN "/ui-scene.request"
enum { SCENE_TOKENS=256 };
static const uint64_t scene_max_ttl_ns=10000000000ULL;

static int scene_read_request(int fd,A5UISceneRequest *request) {
    static const char magic[]="A5_UI_SCENE1 ";
    char line[80];
    ssize_t n=pread(fd,line,sizeof(line),0);
    const size_t start=sizeof(magic)-1;
    const size_t time_start=start+33;
    if(n<(ssize_t)(time_start+2)||n>=(ssize_t)sizeof(line)||
       memcmp(line,magic,start)||line[start+32]!=' '||line[n-1]!='\n')return 0;
    for(size_t i=start;i<start+32;i++)
        if((line[i]<'0'||line[i]>'9')&&(line[i]<'a'||line[i]>'f'))return 0;
    uint64_t deadline=0;
    for(size_t i=time_start;i<(size_t)n-1;i++){
        if(line[i]<'0'||line[i]>'9')return 0;
        unsigned digit=(unsigned)(line[i]-'0');
        if(deadline>(UINT64_MAX-digit)/10)return 0;
        deadline=deadline*10+digit;
    }
    uint64_t now=a5_clock_ns();
    if(deadline<=now||deadline-now>scene_max_ttl_ns)return 0;
    memcpy(request->token,line+start,32);
    request->token[32]=0;
    request->deadline_ns=deadline;
    return 1;
}

int a5_ui_scene_request(A5UISceneRequest *request,uint64_t deadline_ns) {
    static A5UISceneRequest seen[SCENE_TOKENS];
    static unsigned next;
    int fd=open(A5_SCENE_REQUEST,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0)return 0;
    struct stat st;
    int ok=fstat(fd,&st)==0&&S_ISREG(st.st_mode)&&scene_read_request(fd,request);
    close(fd);
    /* A previous notification may race the publication of the next file.
     * Leave that next token untouched until its own notification arrives. */
    if(!ok||request->deadline_ns!=deadline_ns)return 0;
    uint64_t now=a5_clock_ns();
    for(unsigned i=0;i<SCENE_TOKENS;i++)
        if(seen[i].deadline_ns>now&&!strcmp(seen[i].token,request->token))return 0;
    seen[next]=*request;
    next=(next+1)%SCENE_TOKENS;
    return 1;
}

typedef struct { int32_t left,top,right,bottom; } SceneRect;

static int scene_read(const void *object,size_t offset,void *out,size_t size) {
    return object&&readself((const char*)object+offset,out,size);
}

static int scene_exact(void *object,void *klass) {
    return klass&&pointer(object,0x18)==klass;
}

static int scene_visible(void *object) {
    unsigned char flags=0;
    /* CoreGroup and ViewsText stock OnGetVisible both read this bit. */
    return scene_read(object,0x40,&flags,1)&&(flags&1);
}

static const char *scene_bool(int value) {
    return value<0?"null":(value?"true":"false");
}

static void scene_rect(FILE *f,const SceneRect *rect) {
    if(!rect){fputs("null",f);return;}
    fprintf(f,"[%d,%d,%d,%d]",rect->left,rect->top,rect->right,rect->bottom);
}

static void scene_rect_field(FILE *f,void *object,unsigned offset) {
    SceneRect rect;
    scene_rect(f,scene_read(object,offset,&rect,sizeof(rect))?&rect:NULL);
}

static void scene_uint_field(FILE *f,void *object,unsigned offset) {
    uint32_t value;
    if(scene_read(object,offset,&value,sizeof(value)))fprintf(f,"%u",value);
    else fputs("null",f);
}

static void scene_optional_int(FILE *f,int value) {
    if(value>=0)fprintf(f,"%d",value);
    else fputs("null",f);
}

static void scene_layout(FILE *f,const A5UIScene *s) {
    void *pages=scene_exact(s->pages,s->pages_class)?s->pages:NULL;
    void *position=scene_exact(s->position,s->position_class)?s->position:NULL;
    void *live_layer=pointer(s->app,0x4b0);
    int attached=live_layer&&pointer(live_layer,0x30)==s->app;
    void *liveview=attached&&pointer(s->liveview,0x30)==live_layer?s->liveview:NULL;
    fputs(",\"layout\":{\"source\":",f);
    scene_rect_field(f,pages,0x12f8);
    fputs(",\"derived\":",f);
    scene_rect_field(f,pages,0x1328);
    fputs(",\"rotation\":",f);
    scene_uint_field(f,pages,0x136c);
    fputs(",\"device_orientation\":",f);
    scene_uint_field(f,position,0x38);
    uint32_t size[2];
    fputs(",\"device_size\":",f);
    if(scene_read(position,0x28,size,sizeof(size)))fprintf(f,"[%u,%u]",size[0],size[1]);
    else fputs("null",f);
    fputs(",\"liveview_canvas_bounds\":",f);
    scene_rect_field(f,liveview,0x50);
    fputs(",\"photo_aspect\":",f);
    scene_optional_int(f,s->photo_aspect);
    fputs(",\"photo_zoom\":",f);
    scene_optional_int(f,s->photo_zoom);
    fputs(",\"last_extension_refresh_monotonic_ns\":",f);
    if(s->last_layout_refresh_ns)fprintf(f,"%llu",(unsigned long long)s->last_layout_refresh_ns);
    else fputs("null",f);
    void *page=pointer(s->menu_layer,0xb8);
    uint32_t menu_count=0;
    int has_count=scene_read(s->app,0x4c8c,&menu_count,sizeof(menu_count));
    const char *current=!s->menu_layer?"unknown":page?(page==s->lut_page?"lut":"native_menu"):
                         (menu_count?"parameter_menu":(attached?"liveview":"unknown"));
    fprintf(f,"},\"native_menu\":{\"current_page\":\"%s\",\"menu_count\":",current);
    if(has_count)fprintf(f,"%u",menu_count);else fputs("null",f);
    fputs(",\"dialog_count\":",f);
    scene_uint_field(f,s->app,0x4c88);
    fprintf(f,",\"usb_dialog\":%s,\"liveview_attached\":%s}",
            scene_bool(s->usb_dialog),scene_bool(s->app?attached:-1));
}

static void scene_grid_image(FILE *f,const A5UIScene *s,void *grid,void *owner,
                             unsigned offset,int parent_visible) {
    void *image=(char*)grid+offset;
    if(!scene_exact(image,s->grid_image_class)||pointer(image,0x30)!=owner){
        fputs("null",f);
        return;
    }
    fputs("{\"bounds\":",f);
    scene_rect_field(f,image,0x50);
    fprintf(f,",\"visible\":%s}",scene_bool(parent_visible&&(word(image,0x94)&0x100)));
}

static void scene_grid(FILE *f,const A5UIScene *s) {
    /* GridPage is an embedded field on both exact stock apps. The observed
     * raw Grid rectangle and the rendered images' local rectangles differ. */
    void *grid=s->app?(char*)s->app+0x960:NULL;
    if(!scene_exact(grid,s->grid_class)||pointer(grid,0x30)!=s->app){
        fputs(",\"grid\":null",f);
        return;
    }
    fputs(",\"grid\":{\"native_rect\":",f);
    scene_rect_field(f,grid,0x240);
    fputs(",\"bounds\":",f);
    scene_rect_field(f,grid,0x50);
    int shown=scene_visible(grid);
    fprintf(f,",\"visible\":%s,\"landscape_image\":",scene_bool(shown));
    scene_grid_image(f,s,grid,grid,0x3b8,shown);
    void *portrait=(char*)grid+0xa30;
    fputs(",\"portrait_parent_bounds\":",f);
    portrait=pointer(portrait,0x30)==grid?portrait:NULL;
    scene_rect_field(f,portrait,0x50);
    fputs(",\"portrait_image\":",f);
    if(portrait)scene_grid_image(f,s,grid,portrait,0xde8,shown&&scene_visible(portrait));
    else fputs("null",f);
    fputc('}',f);
}

static int scene_same_request(int fd,const A5UISceneRequest *request) {
    struct stat open_stat,live_stat;
    A5UISceneRequest current;
    return fstat(fd,&open_stat)==0&&S_ISREG(open_stat.st_mode)&&
           lstat(A5_SCENE_REQUEST,&live_stat)==0&&
           open_stat.st_dev==live_stat.st_dev&&open_stat.st_ino==live_stat.st_ino&&
           scene_read_request(fd,&current)&&current.deadline_ns==request->deadline_ns&&
           !strcmp(current.token,request->token);
}

static void scene_write_response(const A5UISceneRequest *request,unsigned display,
                                 const char *data,size_t length) {
    char final[sizeof(A5_RUN)+56],tmp[sizeof(A5_RUN)+60];
    snprintf(final,sizeof(final),A5_RUN "/ui-scene-%s-%u.json",request->token,display);
    snprintf(tmp,sizeof(tmp),"%s.tmp",final);
    int request_fd=open(A5_SCENE_REQUEST,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if(request_fd<0)return;
    if(flock(request_fd,LOCK_SH|LOCK_NB)==0&&scene_same_request(request_fd,request)){
        int fd=open(tmp,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600);
        if(fd>=0){
            ssize_t written=write(fd,data,length);
            int closed=close(fd);
            if(written!=(ssize_t)length||closed||!scene_same_request(request_fd,request)||
               rename(tmp,final)!=0)unlink(tmp);
        }
    }
    close(request_fd);
}

void a5_ui_scene_publish(const A5UISceneRequest *request,unsigned display,const A5UIScene *scene, uint64_t start) {
    uint64_t observed=a5_clock_ns();
    if(display>1||observed>=request->deadline_ns)return;
    if(!start)return;
    char *body=NULL;
    size_t length=0;
    FILE *f=open_memstream(&body,&length);
    if(!f)return;
    fprintf(f,"{\"schema\":\"a5-ui-scene-screen/v1\",\"token\":\"%s\",\"display\":%u,\"monotonic_ns\":%llu,\"pid\":%ld,\"start_ticks\":%llu,\"state\":\"%s\"",
            request->token,display,(unsigned long long)observed,(long)getpid(),
            (unsigned long long)start,scene->power_allowed?"observed":"power_gated");
    if(scene->power_allowed){
        scene_layout(f,scene);
        scene_grid(f,scene);
        fputs(",\"font_summary\":{},\"lut_rows\":[]",f);
    }
    fputs("}\n",f);
    int failed=ferror(f);
    if(fclose(f))failed=1;
    /* Acquire the request lease only after the UI evidence has been copied.
     * Holding it through the atomic rename prevents cleanup races. */
    if(!failed&&length<=64*1024)scene_write_response(request,display,body,length);
    free(body);
}
