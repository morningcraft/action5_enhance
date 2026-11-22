/* Diagnostic and production processing boundary: replace only display samples.
 * Original camera/record buffers are never written; no Gst elements are added. */
#define _GNU_SOURCE
#include "../standalone_2x/sdk_bridge.h"
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include "../standalone_2x/runtime.h"
#include "../video_lut/video_runtime.h"
#include "preview_processor.h"
#include "front_mirror/front_mirror.h"
#ifdef A5_LIVEVIEW_PERSISTENT
#include "ab24_buffer.h"
#endif
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

#define DIAG "/run/a5-liveview-diag"
enum { PHOTO_DETAIL_WIDTH = 1280, PHOTO_DETAIL_HEIGHT = 960 };
enum { DETAIL_LCD_WIDTH = PHOTO_DETAIL_WIDTH/2, DETAIL_LCD_HEIGHT = PHOTO_DETAIL_HEIGHT/2 };
/* a5_lv_process holds the rendering lock across scaling and rendering. */
static uint8_t detail_1x_nv12[DETAIL_LCD_WIDTH*DETAIL_LCD_HEIGHT*3/2];

static void scale_detail_1x(const uint8_t *y, const uint8_t *uv, unsigned y_pitch, unsigned uv_pitch) {
 uint8_t *output=detail_1x_nv12;
 for(unsigned row=0;row<DETAIL_LCD_HEIGHT;row++){
  const uint8_t *top=y+2*row*y_pitch,*bottom=top+y_pitch;
#ifdef __ARM_NEON
  for(unsigned col=0;col<DETAIL_LCD_WIDTH;col+=8){
   uint16x8_t sum=vaddq_u16(vpaddlq_u8(vld1q_u8(top+2*col)),vpaddlq_u8(vld1q_u8(bottom+2*col)));
   vst1_u8(output+col,vrshrn_n_u16(sum,2));
  }
#else
  for(unsigned col=0;col<DETAIL_LCD_WIDTH;col++){
   unsigned x=2*col;
   output[col]=(top[x]+top[x+1]+bottom[x]+bottom[x+1]+2)/4;
  }
#endif
  output+=DETAIL_LCD_WIDTH;
 }
 for(unsigned row=0;row<DETAIL_LCD_HEIGHT/2;row++){
  const uint8_t *top=uv+2*row*uv_pitch,*bottom=top+uv_pitch;
#ifdef __ARM_NEON
  for(unsigned col=0;col<DETAIL_LCD_WIDTH;col+=16){
   uint8x16x2_t a=vld2q_u8(top+2*col),b=vld2q_u8(bottom+2*col);
   uint8x8x2_t pair;
   pair.val[0]=vrshrn_n_u16(vaddq_u16(vpaddlq_u8(a.val[0]),vpaddlq_u8(b.val[0])),2);
   pair.val[1]=vrshrn_n_u16(vaddq_u16(vpaddlq_u8(a.val[1]),vpaddlq_u8(b.val[1])),2);
   vst2_u8(output+col,pair);
  }
#else
  for(unsigned col=0;col<DETAIL_LCD_WIDTH;col+=2)
   for(unsigned component=0;component<2;component++){
    unsigned x=2*col+component;
    output[col+component]=(top[x]+top[x+2]+bottom[x]+bottom[x+2]+2)/4;
   }
#endif
  output+=DETAIL_LCD_WIDTH;
 }
}
#ifdef A5_LIVEVIEW_PERSISTENT
#define LIVE_LOG A5_RUN "/liveview.log"
static int mode=2,remaining,cleanup,resolved;
#else
#define LIVE_LOG DIAG "/processing.log"
static int mode,remaining,cleanup,resolved;
#endif
typedef struct { void *memory; unsigned flags; void *data; size_t size,maxsize; void *user[4],*reserved[4]; } MapInfo;
typedef struct { unsigned flags; void *info; } Meta;
typedef struct { Meta meta; void *buffer; unsigned flags; int format,id; unsigned width,height,n_planes; size_t offset[4]; int stride[4]; } VideoMeta;
_Static_assert(offsetof(MapInfo,data)==16,"GstMapInfo ABI");
_Static_assert(offsetof(VideoMeta,offset)==48,"GstVideoMeta ABI");
_Static_assert(offsetof(VideoMeta,stride)==80,"GstVideoMeta ABI");

static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static unsigned long calls,changed,errors,total_us,max_us,linear_frames;
#ifdef A5_LIVEVIEW_PERSISTENT
static unsigned long shared_main_frames;
static unsigned long detail_roi_frames;
static unsigned long detail_1x_frames;
static unsigned long ab24_frames, ab24_fallbacks;
#endif
static unsigned long resource_failures,resource_identity_frames;
static unsigned blocked_resource;
static uint64_t resource_retry_at;
static int resource_pending;
static char resource_error[256];
static _Thread_local int drop_this_call;
static unsigned latest_id,latest_strength;
#ifdef A5_LIVEVIEW_PERSISTENT
static uint64_t published_at;
static unsigned long published_calls,published_changed;
#endif
static char last_error[256];
static A5Preview *processor;
static int cache_mode=-1;
static int cache_enabled;

/* The native 16:9 photo and video pipelines share 1280x720 caps. */
static int photo_lut_format_16_9(void) {
 A5PhotoLutFormat format=a5_photo_lut_format();
 return format==A5_PHOTO_LUT_M169||format==A5_PHOTO_LUT_L169;
}

static void *(*sample_buffer)(void*),*(*sample_caps)(void*),*(*sample_segment)(void*);
static void *(*buffer_new)(void*,size_t,void*),*(*buffer_memory)(void*,unsigned),*(*video_meta)(void*);
static int (*buffer_map)(void*,MapInfo*,unsigned),(*buffer_copy)(void*,void*,unsigned,size_t,size_t),(*is_fd)(void*),(*get_fd)(void*);
static void (*buffer_unmap)(void*,MapInfo*),(*buffer_unref)(void*),(*sample_unref)(void*),(*caps_unref)(void*);
static void *(*caps_new)(const char*),*(*sample_new)(void*,void*,void*,void*),*(*caps_structure)(void*,unsigned);
static int (*video_format)(const char*);
static void *(*add_video_meta)(void*,unsigned,int,unsigned,unsigned,unsigned,size_t*,int*);
static const char *(*field_string)(void*,const char*);
static int (*field_int)(void*,const char*,int*);

static void *symbol(const char *name) {
 void *p=dlsym(RTLD_DEFAULT,name);if(p)return p;
 const char *libs[]={"libgstreamer-1.0.so.0","libgstvideo-1.0.so.0","libgstallocators-1.0.so.0",NULL};
 for(int i=0;libs[i];i++){void *h=dlopen(libs[i],RTLD_NOW|RTLD_NOLOAD);if(h){p=dlsym(h,name);if(p)return p;}}
 return NULL;
}
static int resolve(void) {
#define LOAD(dest,name) do {*(void**)(&dest)=symbol(name);if(!dest){snprintf(last_error,sizeof(last_error),"missing %s",name);return -1;}} while(0)
 LOAD(sample_buffer,"gst_sample_get_buffer");LOAD(sample_caps,"gst_sample_get_caps");LOAD(sample_segment,"gst_sample_get_segment");
 LOAD(buffer_new,"gst_buffer_new_allocate");LOAD(buffer_map,"gst_buffer_map");LOAD(buffer_unmap,"gst_buffer_unmap");
 LOAD(buffer_unref,"gst_buffer_unref");LOAD(sample_unref,"gst_sample_unref");LOAD(caps_unref,"gst_caps_unref");
 LOAD(buffer_copy,"gst_buffer_copy_into");LOAD(buffer_memory,"gst_buffer_peek_memory");LOAD(video_meta,"gst_buffer_get_video_meta");
 LOAD(is_fd,"gst_is_fd_memory");LOAD(get_fd,"gst_fd_memory_get_fd");LOAD(caps_new,"gst_caps_from_string");
 LOAD(sample_new,"gst_sample_new");LOAD(caps_structure,"gst_caps_get_structure");LOAD(field_string,"gst_structure_get_string");LOAD(field_int,"gst_structure_get_int");
 LOAD(video_format,"gst_video_format_from_string");LOAD(add_video_meta,"gst_buffer_add_video_meta_full");
#undef LOAD
 return 0;
}
static void logline(const char *fmt,...) {
 FILE *f=fopen(LIVE_LOG,"a");if(!f)return;
 fprintf(f,"%llu ",(unsigned long long)a5_clock_ns());va_list ap;va_start(ap,fmt);vfprintf(f,fmt,ap);va_end(ap);fputc('\n',f);fclose(f);
}
static void publish_status(void) {
#ifdef A5_LIVEVIEW_PERSISTENT
 uint64_t now=a5_clock_ns();if(published_at&&now-published_at<2000000000ULL)return;
 double elapsed=published_at?(double)(now-published_at)/1e9:0;
 char text[2048],safe[sizeof(last_error)],resource_safe[sizeof(resource_error)],cache_text[512],front_text[160];snprintf(safe,sizeof(safe),"%s",last_error);
 a5_front_mirror_stats(front_text,sizeof(front_text));
 char pool_text[160]="null";
#ifdef A5_AB24_BUFFER_POOL
 A5Ab24PoolStats pool={0};
 a5_ab24_output_pool_stats(&pool);
 snprintf(pool_text,sizeof(pool_text),"{\"allocated\":%llu,\"reused\":%llu,\"live\":%llu,\"held\":%llu}",
    (unsigned long long)pool.allocated,(unsigned long long)pool.reused,
    (unsigned long long)pool.live,(unsigned long long)pool.held);
#endif
 A5PreviewCacheStats cache={0};
 A5PreviewSparseStats sparse={0};
 if(processor){
  (void)a5_preview_cache_stats(processor,&cache);
  (void)a5_preview_sparse_stats(processor,&sparse);
 }
 char sparse_text[200];
 snprintf(sparse_text,sizeof(sparse_text),"{\"hits\":%llu,\"misses\":%llu,\"frames\":%llu,\"dense_fallbacks\":%llu}",
    (unsigned long long)sparse.pixel_hits,(unsigned long long)sparse.pixel_misses,
    (unsigned long long)sparse.frames,(unsigned long long)sparse.dense_fallbacks);
 snprintf(cache_text,sizeof(cache_text),"{\"enabled\":%s,\"ready\":%s,\"hits\":%llu,\"misses\":%llu,\"build_ms_total\":%llu,\"active_bytes\":%llu,\"cancelled\":%llu,\"snapshots\":%llu,\"builds\":%llu,\"pair_prepared\":%llu,\"pair_reused\":%llu,\"pair_fallback\":%llu}",cache_enabled?"true":"false",cache.ready?"true":"false",(unsigned long long)cache.hits,(unsigned long long)cache.misses,(unsigned long long)cache.build_ms,(unsigned long long)cache.bytes,(unsigned long long)cache.cancel,(unsigned long long)cache.snapshot_count,(unsigned long long)cache.build_started,(unsigned long long)cache.pair_prepared,(unsigned long long)cache.pair_reused,(unsigned long long)cache.pair_fallback);
 snprintf(resource_safe,sizeof(resource_safe),"%s",resource_error);
 for(char *p=safe;*p;p++)if((unsigned char)*p<32||*p=='"'||*p=='\\')*p=' ';
 for(char *p=resource_safe;*p;p++)if((unsigned char)*p<32||*p=='"'||*p=='\\')*p=' ';
 int n=snprintf(text,sizeof(text),"{\"monotonic_ns\":%llu,\"mode\":%d,\"calls\":%lu,\"linear_frames\":%lu,\"processed\":%lu,\"shared_main_frames\":%lu,\"detail_roi_frames\":%lu,\"detail_1x_frames\":%lu,\"ab24_frames\":%lu,\"ab24_fallbacks\":%lu,\"ab24_pool\":%s,\"errors\":%lu,\"lut_id\":%u,\"strength\":%u,\"source_fps\":%.2f,\"processed_fps\":%.2f,\"mean_us\":%lu,\"max_us\":%lu,\"error\":\"%s\",\"resource_failures\":%lu,\"resource_identity_frames\":%lu,\"resource_pending\":%s,\"resource_error\":\"%s\",\"cache\":%s,\"cache_mode\":%d,\"sparse\":%s,\"front_mirror\":%s}\n",(unsigned long long)now,mode,calls,linear_frames,changed,shared_main_frames,detail_roi_frames,detail_1x_frames,ab24_frames,ab24_fallbacks,pool_text,errors,latest_id,latest_strength,elapsed?(calls-published_calls)/elapsed:0,elapsed?(changed-published_changed)/elapsed:0,changed?total_us/changed:0,max_us,safe,resource_failures,resource_identity_frames,resource_pending?"true":"false",resource_safe,cache_text,cache_mode,sparse_text,front_text);
 if(n>0&&(size_t)n<sizeof(text)) {
  int fd=open(A5_RUN "/liveview-status.part",O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW,0600);
  if(fd>=0){int ok=write(fd,text,(size_t)n)==n;close(fd);if(ok)rename(A5_RUN "/liveview-status.part",A5_RUN "/liveview-status.json");}
 }
 published_at=now;published_calls=calls;published_changed=changed;
#endif
}
static void resource_status(const char *state,unsigned id,const char *reason) {
 logline("RESOURCE_%s id=%u reason=%s",state,id,reason?reason:"");
#ifdef A5_LIVEVIEW_PERSISTENT
 char safe[256],text[512];snprintf(safe,sizeof(safe),"%s",reason?reason:"");
 for(char *p=safe;*p;p++)if((unsigned char)*p<32||*p=='"'||*p=='\\')*p=' ';
 int n=snprintf(text,sizeof(text),"{\"monotonic_ns\":%llu,\"state\":\"%s\",\"id\":%u,\"reason\":\"%s\",\"scope\":\"asset-only\"}\n",(unsigned long long)a5_clock_ns(),state,id,safe);
 int fd=open(A5_RUN "/liveview-resource.part",O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW,0600);
 if(fd>=0){int ok=n>0&&(size_t)n<sizeof(text)&&write(fd,text,(size_t)n)==n;close(fd);if(ok)rename(A5_RUN "/liveview-resource.part",A5_RUN "/liveview-resource.json");}
 published_at=0;
#endif
}
static void record_failure(void) {
#ifdef A5_LIVEVIEW_PERSISTENT
 int fd=open(A5_RUN "/liveview-lut.error.part",O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW,0600);
 if(fd>=0){size_t n=strnlen(last_error,sizeof(last_error));int ok=write(fd,last_error,n)==(ssize_t)n;close(fd);if(ok)rename(A5_RUN "/liveview-lut.error.part",A5_RUN "/liveview-lut.error");}
 published_at=0;
#endif
}
static int load_processor(int photo, int video) {
 if(!processor){processor=a5_preview_create(last_error,sizeof(last_error));cache_mode=-1;cache_enabled=0;}
 if(!processor)return -1;
 int wanted=1;
#ifdef A5_LIVEVIEW_PERSISTENT
 wanted=!(access(A5_RUN "/diagnostics-enabled",F_OK)==0&&access(A5_RUN "/preview-cache.disabled",F_OK)==0);
#ifdef A5_PREVIEW_CACHE_TRIAL
 if(wanted&&photo&&access(A5_RUN "/preview-cache.inline",F_OK)==0)wanted=5;
 if(wanted&&video&&access(A5_RUN "/preview-cache.inline-video",F_OK)==0)wanted=5;
#else
 (void)photo;
 (void)video;
#endif
#else
 (void)photo;
 (void)video;
#endif
 if(wanted!=cache_mode){
  int result=a5_preview_cache_enable(processor,wanted);cache_mode=wanted;cache_enabled=wanted&&result==0;
  logline("CACHE_CONFIG enabled=%d rc=%d",wanted,result);
 }
 return 0;
}
int a5_lv_configure(int requested,int max_frames) {
 if(requested<0||requested>2||max_frames<0||max_frames>100000)return -1;
 pthread_mutex_lock(&lock);
 mode=requested;remaining=max_frames;cleanup=requested==0;last_error[0]=0;
 logline("CONFIG mode=%d max=%d",mode,remaining);pthread_mutex_unlock(&lock);return 0;
}
int a5_lv_stats(char *out,size_t n) {
 pthread_mutex_lock(&lock);
 char safe[sizeof(last_error)];snprintf(safe,sizeof(safe),"%s",last_error);
 for(char *p=safe;*p;p++)if((unsigned char)*p<32||*p=='"'||*p=='\\')*p=' ';
 int r=snprintf(out,n,"{\"calls\":%lu,\"changed\":%lu,\"errors\":%lu,\"mode\":%d,\"remaining\":%d,\"processor\":%s,\"mean_us\":%lu,\"max_us\":%lu,\"last_error\":\"%s\"}",calls,changed,errors,mode,remaining,processor?"true":"false",changed?total_us/changed:0,max_us,safe);
 pthread_mutex_unlock(&lock);return r;
}
void a5_lv_release(void *sample) {if(sample&&sample_unref)sample_unref(sample);}
int a5_lv_drop_current(void) {return drop_this_call!=0;}

#if defined(A5_LIVEVIEW_PERSISTENT) && defined(A5_AB24_SINK_BRIDGE)
static int ab24_enabled(void) {
 if(access(A5_RUN "/photo-ab24.disabled",F_OK)==0)return 0;
#ifdef A5_AB24_DAILY
 return 1;
#else
 return access(A5_RUN "/photo-ab24.enabled",F_OK)==0;
#endif
}

/* The front sink applies its own native flip. Preserve the existing
 * compensation in the second buffer before either BO reaches Wayland. */
static void mirror_ab24(const A5Ab24Output *rear, const A5Ab24Output *front,
                        unsigned width, unsigned height) {
 for(unsigned row=0;row<height;row++){
  const uint32_t *src=(const uint32_t*)(rear->data+row*rear->stride);
  uint32_t *dst=(uint32_t*)(front->data+row*front->stride);
  unsigned col=0;
#ifdef __ARM_NEON
  for(;col+4<=width;col+=4){
   uint32x4_t pair=vrev64q_u32(vld1q_u32(src+width-col-4));
   vst1q_u32(dst+col,vextq_u32(pair,pair,2));
  }
#endif
  for(;col<width;col++)dst[col]=src[width-1-col];
 }
}

static void audit_ab24(const A5Ab24Output *rear, const A5Ab24Output *front,
                       const uint8_t *y, const uint8_t *uv,
                       unsigned width, unsigned height, unsigned y_pitch,
                       unsigned uv_pitch, const char *lut, unsigned strength) {
 if(unlink(A5_RUN "/photo-ab24-audit.once")!=0)return;
 size_t row_bytes=(size_t)width*4;
 size_t bytes=row_bytes*height;
 uint8_t *reference=malloc(bytes);
 char error[128];
 unsigned rear_diff=0,front_diff=0;
 int rc=reference?a5_preview_render_nv12(processor,y,uv,width,height,y_pitch,uv_pitch,
    lut,(int)strength,709,1,reference,bytes,error,sizeof(error)):-1;
 if(!rc)for(unsigned row=0;row<height;row++){
  const uint8_t *expected=reference+row*row_bytes;
  const uint8_t *shown=rear->data+row*rear->stride;
  const uint8_t *mirrored=front->data+row*front->stride;
  for(unsigned col=0;col<width;col++){
   if(memcmp(expected+col*4,shown+col*4,4))rear_diff++;
   if(memcmp(expected+(width-1-col)*4,mirrored+col*4,4))front_diff++;
  }
 }
 free(reference);
 logline("AB24_AUDIT rc=%d size=%ux%u rear_diff=%u front_diff=%u",rc,width,height,rear_diff,front_diff);
}

static void *photo_ab24_sample(void *input, void *source_buffer,
                               const uint8_t *y, const uint8_t *uv,
                               unsigned width, unsigned height, unsigned y_pitch,
                               unsigned uv_pitch, const char *lut, unsigned strength) {
 A5Ab24Output rear={0},front={0};
 void *caps=NULL,*sample=NULL;
 MapInfo rear_map={0};
 int rear_mapped=0;
 /* The rear DSI output uses a rotated logical space. Its stock SHM
  * composition maps that space correctly; a direct GBM plane does not. */
 rear.stride=(size_t)width*4;
 rear.size=rear.stride*height;
 rear.buffer=buffer_new(NULL,rear.size,NULL);
 if(!rear.buffer||!(rear_mapped=buffer_map(rear.buffer,&rear_map,2))||
    rear_map.size<rear.size||a5_ab24_output_begin(width,height,&front))goto done;
 rear.data=rear_map.data;
 if(a5_preview_render_nv12_strided(processor,y,uv,width,height,y_pitch,uv_pitch,
    lut,(int)strength,709,1,rear.data,rear.size,rear.stride,last_error,sizeof(last_error)))goto done;
 mirror_ab24(&rear,&front,width,height);
 if(access(A5_RUN "/photo-ab24-audit.once",F_OK)==0)
  audit_ab24(&rear,&front,y,uv,width,height,y_pitch,uv_pitch,lut,strength);
 buffer_unmap(rear.buffer,&rear_map);rear_mapped=0;
 if(a5_ab24_output_finish(&front))goto done;
 size_t offsets[4]={0};
 int rear_strides[4]={(int)rear.stride},front_strides[4]={(int)front.stride};
 int format=video_format("RGBA");
 if(!buffer_copy(rear.buffer,source_buffer,3,0,(size_t)-1)||
    !buffer_copy(front.buffer,source_buffer,3,0,(size_t)-1)||
    !add_video_meta(rear.buffer,0,format,width,height,1,offsets,rear_strides)||
    !add_video_meta(front.buffer,0,format,width,height,1,offsets,front_strides))goto done;
 a5_front_mark_owned(rear.buffer);
 if(a5_front_attach_paired(rear.buffer,front.buffer))goto done;
 front.buffer=NULL; /* rear qdata now holds the companion's buffer reference */
 char text[192];
 snprintf(text,sizeof(text),"video/x-raw,format=RGBA,width=%u,height=%u,framerate=30/1,pixel-aspect-ratio=1/1,colorimetry=1:1:5:1",width,height);
 caps=caps_new(text);
 if(caps)sample=sample_new(rear.buffer,caps,sample_segment(input),NULL);
done:
 if(caps)caps_unref(caps);
 a5_ab24_output_discard(&front);
 if(rear_mapped)buffer_unmap(rear.buffer,&rear_map);
 if(rear.buffer)buffer_unref(rear.buffer);
 return sample;
}
#endif

void *a5_lv_process(void *input) {
 drop_this_call=0;
 if(!input)return NULL;
 int lock_result=pthread_mutex_trylock(&lock);
 if(lock_result){drop_this_call=lock_result==EBUSY?EBUSY:1;return NULL;}
 calls++;
#ifdef A5_LIVEVIEW_PERSISTENT
 if(access(A5_HOME "/liveview-lut.disabled",F_OK)==0&&mode==2){mode=1;cleanup=1;}
#endif
 if(cleanup&&processor){a5_preview_destroy(processor);processor=NULL;cleanup=0;logline("PROCESSOR_CLEANUP");}
 latest_id=0;latest_strength=0;
 uint64_t started=a5_clock_ns();void *output=NULL,*out_buffer=NULL,*front_buffer=NULL,*out_caps=NULL;MapInfo map={0},front_map={0},source={0};int mapped=0,front_mapped=0,source_mapped=0,synced=0,source_fd=-1;
 if(!resolved){if(resolve())goto fail;resolved=1;}
#ifdef A5_LIVEVIEW_PERSISTENT
 if(access(A5_RUN "/diagnostics-enabled",F_OK)==0&&access(A5_RUN "/liveview-inject-error",F_OK)==0){unlink(A5_RUN "/liveview-inject-error");snprintf(last_error,sizeof(last_error),"explicit diagnostic failure");goto fail;}
#endif
 void *caps=sample_caps(input),*buffer=sample_buffer(input);if(!caps||!buffer)goto skipped;
 void *structure=caps_structure(caps,0);if(!structure)goto skipped;
 const char *format=field_string(structure,"format"),*compression=field_string(structure,"compression"),*color=field_string(structure,"colorimetry");
 int width=0,height=0;
#ifdef A5_LIVEVIEW_PERSISTENT
 int graded=0;
 if(format&&!strcmp(format,"RGBA")&&field_int(structure,"a5-main-graded",&graded)&&graded==1&&field_int(structure,"width",&width)&&field_int(structure,"height",&height)&&width==1280&&height==720){
  VideoMeta *rgba_meta=video_meta(buffer);A5VideoContext vc=a5_video_context();
  if(rgba_meta&&rgba_meta->format==video_format("RGBA")&&rgba_meta->n_planes==1&&rgba_meta->width==1280&&rgba_meta->height==720&&!rgba_meta->offset[0]&&rgba_meta->stride[0]==5120&&vc.mode==1&&vc.profile==1&&vc.supported){
   A5LutSetting applied=a5_video_active();latest_id=applied.id;latest_strength=applied.strength;a5_front_mark_owned(buffer);linear_frames++;changed++;shared_main_frames++;drop_this_call=0;
   unsigned long us=(unsigned long)((a5_clock_ns()-started)/1000);total_us+=us;if(us>max_us)max_us=us;goto skipped;
  }
 }
#endif
 if(!format||strcmp(format,"NV12")||(compression&&strcmp(compression,"none"))||!color||strcmp(color,"bt709")||
    !field_int(structure,"width",&width)||!field_int(structure,"height",&height))goto skipped;
 const int detail=width==PHOTO_DETAIL_WIDTH&&height==PHOTO_DETAIL_HEIGHT;
 const int shared_wide=width==1280&&height==720;
 const int photo16=shared_wide&&photo_lut_format_16_9()&&a5_video_context().mode!=1;
 const int video=shared_wide&&!photo16;
 if(!detail&&!shared_wide&&(width!=960||height!=720))goto skipped;
 /* Linear GBM is never sent to the native direct-display path. Keep one
  * RGBA family across LUT ON/OFF; a failed conversion drops only this frame. */
 drop_this_call=1;
 /* Shared 16:9 linear preview stays in the owned RGBA family when the
  * grading path is disabled, including on the stock photo profiles. */
 if(!mode&&!shared_wide)goto skipped;
 VideoMeta *meta=video_meta(buffer);void *memory=buffer_memory(buffer,0);
 if(!meta||meta->n_planes!=2||meta->width!=(unsigned)width||meta->height!=(unsigned)height||
    meta->stride[0]<width||meta->stride[1]<width||meta->stride[0]>8192||meta->stride[1]>8192||!memory||!is_fd(memory)){snprintf(last_error,sizeof(last_error),"linear NV12 metadata contract");goto fail;}
 linear_frames++;
 A5LutSetting setting={0,0};
 if(mode==2){
  if(video){A5VideoContext vc=a5_video_context();if(vc.mode==1&&vc.profile==A5_VIDEO_PROFILE_STANDARD&&vc.supported)setting=a5_video_active();}
  else if(a5_photo_feature(A5_FEATURE_LUT_PREVIEW))setting=a5_lut_active();
  latest_id=setting.id;latest_strength=setting.strength;
 }
 char lut[512];const char *lutpath=NULL;
 if(setting.id){A5CatalogEntry asset;int found=video?a5_catalog_video_lookup(A5_VIDEO_PROFILE_STANDARD,setting.id,&asset):a5_catalog_lookup(setting.id,&asset);if(!found)goto skipped;snprintf(lut,sizeof(lut),"%s",asset.path);lutpath=lut;}
 source_fd=get_fd(memory);uint64_t sync_flags=1;
 if(source_fd<0||ioctl(source_fd,_IOW('b',0,uint64_t),&sync_flags)){snprintf(last_error,sizeof(last_error),"source DMA sync start: %d",errno);goto fail;}
 synced=1;source_mapped=buffer_map(buffer,&source,1);
 if(!source_mapped||meta->offset[0]>source.size||meta->offset[1]>source.size||
    (size_t)meta->stride[0]*(height-1)+(size_t)width>source.size-meta->offset[0]||
    (size_t)meta->stride[1]*(height/2-1)+(size_t)width>source.size-meta->offset[1]){snprintf(last_error,sizeof(last_error),"source NV12 plane bounds");goto fail;}
 const uint8_t *y_plane=(const uint8_t*)source.data+meta->offset[0];
 const uint8_t *uv_plane=(const uint8_t*)source.data+meta->offset[1];
 unsigned y_pitch=meta->stride[0],uv_pitch=meta->stride[1];
 const int daily=detail&&a5_photo_detail_daily();
 A5PhotoCrop aspect=(video||photo16)?A5_PHOTO_FULL:a5_photo_aspect();
 const int crop=aspect==A5_PHOTO_FULL&&detail&&a5_zoom()==2&&(daily||access(A5_RUN "/preview-detail-roi.enabled",F_OK)==0);
 const int half_1x=daily&&!crop;
 if(crop){
  /* The validated source keeps its original pitches. Both coordinates are
   * even, so the interleaved chroma pairs remain aligned. */
  const int left=width/4,top=height/4;
  y_plane+=(size_t)top*meta->stride[0]+left;
  uv_plane+=(size_t)(top/2)*meta->stride[1]+left;
  width/=2;
  height/=2;
 }else if(half_1x){
  scale_detail_1x(y_plane,uv_plane,y_pitch,uv_pitch);
  y_plane=detail_1x_nv12;
  uv_plane=detail_1x_nv12+DETAIL_LCD_WIDTH*DETAIL_LCD_HEIGHT;
  width=DETAIL_LCD_WIDTH;
  height=DETAIL_LCD_HEIGHT;
  y_pitch=uv_pitch=DETAIL_LCD_WIDTH;
 }
 if(detail&&aspect!=A5_PHOTO_FULL) {
  /* Send an aspect-correct display sample to the stock sink. Its native
   * fit-to-window logic handles both screens and menu backgrounds. */
  A5Nv12Window window=a5_photo_preview_window(width,height,aspect);
  y_plane+=(size_t)window.y*y_pitch+window.x;
  uv_plane+=(size_t)(window.y/2)*uv_pitch+window.x;
  width=window.width;
  height=window.height;
 }
 if(load_processor(!video,video))goto fail;
#if defined(A5_LIVEVIEW_PERSISTENT) && defined(A5_AB24_SINK_BRIDGE)
 if(!video&&daily&&a5_eligible()&&!resource_pending&&
    ab24_enabled()&&
    access(DIAG "/capture-output",F_OK)!=0&&
    access(A5_RUN "/liveview-inject-resource-once",F_OK)!=0){
  output=photo_ab24_sample(input,buffer,y_plane,uv_plane,(unsigned)width,(unsigned)height,
                           y_pitch,uv_pitch,lutpath,setting.id?setting.strength:0);
  if(output){ab24_frames++;goto complete;}
  ab24_fallbacks++;
 }
#endif
 size_t bytes=(size_t)width*height*4;out_buffer=buffer_new(NULL,bytes,NULL);
 if(out_buffer)mapped=buffer_map(out_buffer,&map,2);
 if(!out_buffer||!mapped||map.size<bytes){snprintf(last_error,sizeof(last_error),"output allocation/map");goto fail;}
 int dual_write=width==960&&getenv("A5_PREVIEW_DUAL_WRITE")&&
                !strcmp(getenv("A5_PREVIEW_DUAL_WRITE"),"1");
 if(dual_write){
  front_buffer=buffer_new(NULL,bytes,NULL);
  if(front_buffer)front_mapped=buffer_map(front_buffer,&front_map,2);
  if(!front_buffer||!front_mapped||front_map.size<bytes){
   if(front_mapped){buffer_unmap(front_buffer,&front_map);front_mapped=0;}
   if(front_buffer){buffer_unref(front_buffer);front_buffer=NULL;}
  }
 }
 /* Storage export can temporarily remove an imported cache path. This is
  * an asset failure, never permission to disable every LUT permanently.
  * Keep the same owned RGBA sample family while retrying that asset. */
 int forced_resource=0;
#ifdef A5_LIVEVIEW_PERSISTENT
 if(setting.id&&access(A5_RUN "/diagnostics-enabled",F_OK)==0&&access(A5_RUN "/liveview-inject-resource-once",F_OK)==0){
  unlink(A5_RUN "/liveview-inject-resource-once");lutpath=DIAG "/missing-resource.a5lt";forced_resource=1;
 }
#endif
 int fallback=setting.id&&blocked_resource==setting.id&&a5_clock_ns()<resource_retry_at&&!forced_resource;
 int render=0;
 if(!fallback){
  if(front_buffer)render=a5_preview_render_nv12_pair(processor,y_plane,uv_plane,
   (unsigned)width,(unsigned)height,y_pitch,uv_pitch,lutpath,setting.id?(int)setting.strength:0,709,1,
   map.data,bytes,front_map.data,bytes,last_error,sizeof(last_error));
  else render=a5_preview_render_nv12(processor,y_plane,uv_plane,
   (unsigned)width,(unsigned)height,y_pitch,uv_pitch,lutpath,setting.id?(int)setting.strength:0,709,1,
   map.data,bytes,last_error,sizeof(last_error));
 }
 /* The companion is opportunistic.  A pair-only allocation/API failure must
  * retain the proven rear path and let the existing front mirror handle it. */
 if(front_buffer&&render!=0&&render!=A5_PREVIEW_RESOURCE_ERROR){
  if(front_mapped){buffer_unmap(front_buffer,&front_map);front_mapped=0;}
  buffer_unref(front_buffer);front_buffer=NULL;
  render=a5_preview_render_nv12(processor,y_plane,uv_plane,
   (unsigned)width,(unsigned)height,y_pitch,uv_pitch,lutpath,setting.id?(int)setting.strength:0,709,1,
   map.data,bytes,last_error,sizeof(last_error));
 }
 if(render==A5_PREVIEW_RESOURCE_ERROR){
  resource_failures++;fallback=1;
  if(!resource_pending||blocked_resource!=setting.id){snprintf(resource_error,sizeof(resource_error),"%s",last_error);resource_status("unavailable",setting.id,resource_error);}
  resource_pending=1;blocked_resource=setting.id;resource_retry_at=a5_clock_ns()+500000000ULL;
 }
 if(fallback){
  resource_identity_frames++;latest_id=latest_strength=0;
  if(front_buffer)render=a5_preview_render_nv12_pair(processor,y_plane,uv_plane,
   (unsigned)width,(unsigned)height,y_pitch,uv_pitch,NULL,0,709,1,
   map.data,bytes,front_map.data,bytes,last_error,sizeof(last_error));
  else render=a5_preview_render_nv12(processor,y_plane,uv_plane,
   (unsigned)width,(unsigned)height,y_pitch,uv_pitch,NULL,0,709,1,
   map.data,bytes,last_error,sizeof(last_error));
 }else if(!render&&setting.id&&resource_pending){
  resource_pending=0;blocked_resource=0;resource_retry_at=0;resource_error[0]=0;resource_status("restored",setting.id,"");
 }
 if(render)goto fail;
 /* Only newly allocated LCD copies enter the SDK; input/recording stays untouched. */
 a5_sdk_display_copy(map.data,bytes,(unsigned)width,(unsigned)height,0);
 if(front_mapped)a5_sdk_display_copy(front_map.data,bytes,(unsigned)width,(unsigned)height,1);
 if(access(DIAG "/capture-output",F_OK)==0){
  char name[256];snprintf(name,sizeof(name),DIAG "/output-%d-%u-%u.rgba",mode,setting.id,setting.strength);
  int fd=open(name,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);
  if(fd>=0){size_t at=0;while(at<bytes){ssize_t n=write(fd,(char*)map.data+at,bytes-at);if(n<=0)break;at+=(size_t)n;}close(fd);}
 }
 buffer_unmap(out_buffer,&map);mapped=0;
 if(front_mapped){buffer_unmap(front_buffer,&front_map);front_mapped=0;}
 if(!buffer_copy(out_buffer,buffer,3,0,(size_t)-1)){snprintf(last_error,sizeof(last_error),"timestamp copy");goto fail;}
 size_t offsets[4]={0};int strides[4]={width*4,0,0,0};
 if(!add_video_meta(out_buffer,0,video_format("RGBA"),(unsigned)width,(unsigned)height,1,offsets,strides)){snprintf(last_error,sizeof(last_error),"owned RGBA metadata");goto fail;}
 if(front_buffer&&(!buffer_copy(front_buffer,buffer,3,0,(size_t)-1)||!add_video_meta(front_buffer,0,video_format("RGBA"),(unsigned)width,(unsigned)height,1,offsets,strides))){snprintf(last_error,sizeof(last_error),"paired RGBA metadata");goto fail;}
 a5_front_mark_owned(out_buffer);
 if(front_buffer&&a5_front_attach_paired(out_buffer,front_buffer)==0)front_buffer=NULL;
 /* Decoded R'G'B' retains the incoming BT709 transfer and primaries. */
 char rgba_caps[192];snprintf(rgba_caps,sizeof(rgba_caps),"video/x-raw,format=RGBA,width=%d,height=%d,framerate=30/1,pixel-aspect-ratio=1/1,colorimetry=1:1:5:1",width,height);
 out_caps=caps_new(rgba_caps);
 if(!out_caps){snprintf(last_error,sizeof(last_error),"RGBA caps");goto fail;}
 output=sample_new(out_buffer,out_caps,sample_segment(input),NULL);
 if(!output){snprintf(last_error,sizeof(last_error),"output sample");goto fail;}
#if defined(A5_LIVEVIEW_PERSISTENT) && defined(A5_AB24_SINK_BRIDGE)
complete:
#endif
 drop_this_call=0;
#ifdef A5_LIVEVIEW_PERSISTENT
 if(crop)detail_roi_frames++;
 if(half_1x)detail_1x_frames++;
#endif
 changed++;unsigned long us=(unsigned long)((a5_clock_ns()-started)/1000);total_us+=us;if(us>max_us)max_us=us;
 if(changed<=3||changed%300==0)logline("FRAME mode=%d lut=%u strength=%u us=%lu output=%dx%d roi=%d aspect=%u",mode,setting.id,setting.strength,us,width,height,crop,(unsigned)aspect);
 if(remaining>0&&!--remaining){mode=0;cleanup=1;logline("FRAME_LIMIT");}
 goto done;
fail:
 errors++;drop_this_call=1;mode=mode==2?1:0;cleanup=1;record_failure();logline("FAIL %s",last_error);
done:
 if(mapped&&out_buffer)buffer_unmap(out_buffer,&map);if(front_mapped&&front_buffer)buffer_unmap(front_buffer,&front_map);
 if(source_mapped)buffer_unmap(buffer,&source);
 if(synced){uint64_t flags=5;if(ioctl(source_fd,_IOW('b',0,uint64_t),&flags)){mode=mode==2?1:0;cleanup=1;errors++;drop_this_call=1;snprintf(last_error,sizeof(last_error),"source DMA sync end %d",errno);record_failure();logline("FAIL %s",last_error);if(output){sample_unref(output);output=NULL;}}}
 if(front_buffer)buffer_unref(front_buffer);if(out_buffer)buffer_unref(out_buffer);if(out_caps)caps_unref(out_caps);
skipped:
 publish_status();
 pthread_mutex_unlock(&lock);return output;
}

#ifdef A5_LIVEVIEW_PERSISTENT
/* Account for the generated main-frame preview and preserve the LCD mirror
 * marker before invoking native fanout with the remote endpoint disabled. */
static int display_record_lcd(void *sample,int *busy){
 int result=-1;
 void *owned=a5_lv_process(sample);
 if(!owned&&drop_this_call){
  if(busy)*busy=drop_this_call==EBUSY;
  return -1;
 }
 int ran=a5_lv_display_endpoint(owned?owned:sample,A5_PREVIEW_LCD,&result);
 if(owned)a5_lv_release(owned);
 return ran?result:-1;
}

int a5_lv_display_record_lcd(void *sample){
 return display_record_lcd(sample,NULL);
}

int a5_lv_display_record_main_lcd(void *sample,int *busy){
 if(!busy)return -1;
 *busy=0;
 return display_record_lcd(sample,busy);
}

int a5_lv_display_record_remote(void *sample,int *result){
 return a5_lv_display_endpoint(sample,A5_PREVIEW_REMOTE,result);
}

/* Only the proved same-firmware configuration read at +a5e4 is changed. */
static const char *(*native_get_string)(void*,const char*);
static int (*native_get_int)(void*,const char*,int*);
static pthread_once_t getter_once=PTHREAD_ONCE_INIT;
static int (*video_native_capture)(void);
static void resolve_getters(void) {
 *(void**)&video_native_capture=dlsym(RTLD_DEFAULT,"a5_video_preview_native_capture");
 void *h=dlopen("libgstreamer-1.0.so.0",RTLD_NOW|RTLD_NOLOAD);
 if(h){*(void**)(&native_get_string)=dlsym(h,"gst_structure_get_string");*(void**)(&native_get_int)=dlsym(h,"gst_structure_get_int");}
}

/* Candidate scope: the two dimension reads of the pinned framework's
 * 960x720 NV12 capture preview. Callers outside this parser keep the native
 * values, including the metadata reads that describe delivered frames. */
int gst_structure_get_int(void *structure,const char *field,int *value) {
 pthread_once(&getter_once,resolve_getters);
 if(!native_get_int)return 0;
 int ok=native_get_int(structure,field,value);
 if(!ok||!value||!field||!native_get_string)return ok;
 if(strcmp(field,"width")&&strcmp(field,"height"))return ok;
 if(!a5_photo_detail_enabled()||access(A5_HOME "/liveview-lut.disabled",F_OK)==0)return ok;
 Dl_info caller={0};
 void *ret=__builtin_return_address(0);
 if(!dladdr(ret,&caller)||!caller.dli_fname||
    !strstr(caller.dli_fname,"libgst_frwk_base"))return ok;
 uintptr_t offset=(uintptr_t)ret-(uintptr_t)caller.dli_fbase;
 if(offset!=0xa320&&offset!=0xa398)return ok;
 int width=0,height=0;
 const char *format=native_get_string(structure,"format");
 if(!format||strcmp(format,"NV12")||!native_get_int(structure,"width",&width)||
    !native_get_int(structure,"height",&height)||width!=960||height!=720)return ok;
 if(offset==0xa320&&!strcmp(field,"width"))*value=PHOTO_DETAIL_WIDTH;
 if(offset==0xa398&&!strcmp(field,"height")){
  *value=PHOTO_DETAIL_HEIGHT;
  logline("PHOTO_DETAIL_REQUEST width=%d height=%d",PHOTO_DETAIL_WIDTH,PHOTO_DETAIL_HEIGHT);
 }
 return ok;
}
const char *gst_structure_get_string(void *structure,const char *field) {
 pthread_once(&getter_once,resolve_getters);
 if(!native_get_string)return NULL;
 const char *value=native_get_string(structure,field);
 if(access(A5_HOME "/liveview-lut.disabled",F_OK)==0)return value;
 if(!field||strcmp(field,"compression")||!value||strcmp(value,"ubwc")||!native_get_int)return value;
 Dl_info caller={0};void *ret=__builtin_return_address(0);
 if(!dladdr(ret,&caller)||!caller.dli_fname||!strstr(caller.dli_fname,"libgst_frwk_base")||
    (uintptr_t)ret-(uintptr_t)caller.dli_fbase!=0xa5e4)return value;
 int w=0,h=0;const char *format=native_get_string(structure,"format"),*color=native_get_string(structure,"colorimetry");
 if(format&&!strcmp(format,"NV12")&&native_get_int(structure,"width",&w)&&native_get_int(structure,"height",&h)&&(w==960||w==1280)&&h==720){
  if(w==960&&!a5_photo_feature(A5_FEATURE_PHOTO_VIEW))return value;
  logline("LINEAR_CANDIDATE width=%d height=%d color=%s",w,h,color?color:"absent");
  if(w==1280&&video_native_capture&&video_native_capture())return value;
  if(w==960||(color&&!strcmp(color,"bt709"))){logline("LINEAR_CONFIG width=%d height=%d",w,h);return "none";}
 }
 return value;
}
int gst_frwk_display_push_sample(void *sample) {
 static int (*real)(void*);
 if(!real){void *h=dlopen("libgst_frwk_base.so",RTLD_NOW|RTLD_NOLOAD);if(h)*(void**)(&real)=dlsym(h,"gst_frwk_display_push_sample");}
 if(!real)return -1;
 void *owned=a5_lv_process(sample);if(!owned&&a5_lv_drop_current())return 0;
 VideoMeta *source_meta=owned?video_meta(sample_buffer(sample)):NULL;
 void *remote=NULL;
 if(source_meta){
  const int video_preview=source_meta->width==1280&&source_meta->height==720;
  const int photo_detail=source_meta->width==PHOTO_DETAIL_WIDTH&&
                         source_meta->height==PHOTO_DETAIL_HEIGHT&&a5_photo_detail_daily();
  if(video_preview||photo_detail)remote=sample;
 }
 void *previous=a5_lv_set_remote_source(remote);
 int result=real(owned?owned:sample);
 a5_lv_set_remote_source(previous);
 if(owned)a5_lv_release(owned);
 return result;
}
#endif
