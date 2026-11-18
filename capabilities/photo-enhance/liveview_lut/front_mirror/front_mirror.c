/* Display-only compensation for the proved owned-RGBA front-screen path.
 * Never flips the shared producer buffer, rear display, JPEG or stock samples. */
#define _GNU_SOURCE
#include "front_mirror.h"
#include "../../standalone_2x/photo_geometry.h"
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct {void *memory;unsigned flags;void *data;size_t size,maxsize;void *user[4],*reserved[4];} Map;
typedef struct {unsigned flags;void *info;} Meta;
typedef struct {Meta meta;void *buffer;unsigned flags;int format,id;unsigned width,height,n_planes;size_t offset[4];int stride[4];} VideoMeta;
_Static_assert(offsetof(Map,data)==16,"map ABI");
_Static_assert(offsetof(VideoMeta,offset)==48,"video meta ABI");
_Static_assert(offsetof(VideoMeta,stride)==80,"video meta ABI");
static pthread_once_t once=PTHREAD_ONCE_INIT,emit_once=PTHREAD_ONCE_INIT;
static void (*emit)(void*,const char*,...);
static int (*native_display)(void*);
static void *(*get_buffer)(void*),*(*get_caps)(void*),*(*get_segment)(void*),*(*get_structure)(void*,unsigned);
static const char *(*get_string)(void*,const char*);
static int (*get_int)(void*,const char*,int*);
static void *(*get_meta)(void*),*(*allocate)(void*,size_t,void*),*(*new_sample)(void*,void*,void*,void*);
static int (*map_buffer)(void*,Map*,unsigned),(*copy_into)(void*,void*,unsigned,size_t,size_t),(*format_value)(const char*);
static void (*unmap_buffer)(void*,Map*),(*unref_buffer)(void*),(*unref_sample)(void*),(*free_string)(void*);
static char *(*object_name)(void*);
static void *(*add_meta)(void*,unsigned,int,unsigned,unsigned,unsigned,size_t*,int*);
static unsigned (*quark)(const char*);
static void (*set_data)(void*,unsigned,void*,void*);
static void *(*get_data)(void*,unsigned);
static unsigned owned_key,paired_key;
static _Atomic int available;
static _Atomic unsigned long mirrored,paired_consumed,failures,dispatches;
static _Thread_local void *remote_source;
typedef struct {
 void *sample;
 enum A5PreviewEndpoint keep;
} EndpointScope;
static _Thread_local const EndpointScope *endpoint_scope;
static int endpoint_abi_ready;
extern void g_signal_emit_by_name(void*,const char*,...);

void *a5_lv_set_remote_source(void *sample) {
 void *previous=remote_source;
 remote_source=sample;
 return previous;
}

static void *symbol(const char *name) {
 const char *libs[]={"libgstreamer-1.0.so.0","libgstvideo-1.0.so.0","libgobject-2.0.so.0","libglib-2.0.so.0",NULL};
 for(int i=0;libs[i];i++){void *h=dlopen(libs[i],RTLD_NOW|RTLD_NOLOAD);if(h){void *p=dlsym(h,name);if(p)return p;}}
 return NULL;
}
static void init_emit(void) {
 *(void**)(&emit)=dlsym(RTLD_NEXT,"g_signal_emit_by_name");
 void *h=dlopen("libgobject-2.0.so.0",RTLD_NOW|RTLD_NOLOAD);
 if(!emit&&h)*(void**)(&emit)=dlsym(h,"g_signal_emit_by_name");
 if(!emit)abort(); /* never silently drop arbitrary native action signals */
}
static void init(void) {
 pthread_once(&emit_once,init_emit);
 void *h=dlopen("libgst_frwk_base.so",RTLD_NOW|RTLD_NOLOAD);
 if(h)native_display=dlsym(h,"gst_frwk_display_push_sample");
#define LOAD(var,name) do{*(void**)(&var)=symbol(name);if(!var)return;}while(0)
 LOAD(get_buffer,"gst_sample_get_buffer");LOAD(get_caps,"gst_sample_get_caps");LOAD(get_segment,"gst_sample_get_segment");
 LOAD(get_structure,"gst_caps_get_structure");LOAD(get_string,"gst_structure_get_string");LOAD(get_int,"gst_structure_get_int");
 LOAD(get_meta,"gst_buffer_get_video_meta");LOAD(allocate,"gst_buffer_new_allocate");LOAD(map_buffer,"gst_buffer_map");
 LOAD(unmap_buffer,"gst_buffer_unmap");LOAD(unref_buffer,"gst_buffer_unref");LOAD(unref_sample,"gst_sample_unref");
 LOAD(copy_into,"gst_buffer_copy_into");LOAD(add_meta,"gst_buffer_add_video_meta_full");LOAD(format_value,"gst_video_format_from_string");
 LOAD(new_sample,"gst_sample_new");LOAD(object_name,"gst_object_get_name");LOAD(free_string,"g_free");
 LOAD(quark,"g_quark_from_static_string");LOAD(set_data,"gst_mini_object_set_qdata");LOAD(get_data,"gst_mini_object_get_qdata");
#undef LOAD
 owned_key=quark("a5-owned-lv-rgba-v1");paired_key=quark("a5-owned-lv-front-v1");available=emit&&owned_key&&paired_key;
 /* Verified vendor entry, fanout BL sites and eager G_SIGNAL JUMP_SLOT.
  * The active PLT target must either be this bridge or the video bridge
  * whose exact RTLD_NEXT target is this bridge. */
 Dl_info fw={0};
 if(available&&native_display&&dladdr((void*)native_display,&fw)&&fw.dli_fname&&
    !strcmp(fw.dli_fname,"/usr/lib/libgst_frwk_base.so")&&
    (uintptr_t)native_display==(uintptr_t)fw.dli_fbase+0x1e290){
  const unsigned char *base=fw.dli_fbase;
  const uint32_t plt[]={0xb0000250,0xf9442611,0x91212210,0xd61f0220};
  if(*(const uint32_t*)(base+0x1e404)==0x97ff9ed3&&
     *(const uint32_t*)(base+0x1e610)==0x97ff9e50&&
     *(const uint32_t*)(base+0x1e81c)==0x97ff9dcd&&
     !memcmp(base+0x5f50,plt,sizeof(plt))){
   void *target;
   memcpy(&target,base+0x4e848,sizeof(target));
   void *bridge=(void*)g_signal_emit_by_name;
   int (*video_targets_bridge)(const void*,const void*)=
      dlsym(RTLD_DEFAULT,"a5_video_signal_bridge_chains_to");
   endpoint_abi_ready=target==bridge||(video_targets_bridge&&video_targets_bridge(target,bridge));
  }
 }
}

int a5_lv_display_endpoint(void *sample,enum A5PreviewEndpoint keep,int *result){
 int saved=errno;
 pthread_once(&once,init);
 if(!endpoint_abi_ready||!sample||!result||
    (keep!=A5_PREVIEW_LCD&&keep!=A5_PREVIEW_REMOTE)){errno=saved;return 0;}
 const EndpointScope scope={sample,keep};
 const EndpointScope *previous=endpoint_scope;
 void *previous_remote=a5_lv_set_remote_source(NULL);
 endpoint_scope=&scope;
 errno=saved;
 *result=native_display(sample);
 int native_errno=errno;
 endpoint_scope=previous;
 a5_lv_set_remote_source(previous_remote);
 errno=native_errno;
 return 1;
}

static const char *endpoint_name(void *caller){
 uintptr_t offset=(uintptr_t)caller-(uintptr_t)native_display;
 if(offset==0x178)return "lv_front_src";
 if(offset==0x384)return "lv_rear_src";
 if(offset==0x590)return "rlv_src";
 return NULL;
}

static int omit_endpoint(void *object,const char *signal,void *sample,void *return_value,void *caller){
 const EndpointScope *scope=endpoint_scope;
 if(!scope||scope->sample!=sample||!object||!signal||strcmp(signal,"push-sample")||!return_value)return 0;
 const char *name=endpoint_name(caller);
 if(!name)return 0;
 const int is_remote=(uintptr_t)caller==(uintptr_t)native_display+0x590;
 if(is_remote!=(scope->keep==A5_PREVIEW_LCD))return 0;
 char *actual=object_name(object);
 const int exact=actual&&!strcmp(actual,name);
 if(actual)free_string(actual);
 if(exact||is_remote){
  /* A pinned RLV callsite must never send a known synthetic RGB sample,
   * even when the expected RLV name could not be confirmed. */
  *(int*)return_value=0;
  return 1;
 }
 return 0;
}
void a5_front_mark_owned(void *buffer) {
 pthread_once(&once,init);
 if(available&&buffer)set_data(buffer,owned_key,(void*)(uintptr_t)1,NULL);
}
int a5_front_attach_paired(void *rear_buffer, void *front_buffer) {
 pthread_once(&once,init);
 if(!available||!rear_buffer||!front_buffer||get_data(rear_buffer,paired_key)!=NULL)return -1;
 /* GstMiniObject qdata owns the allocation reference.  gst_sample_new below
  * takes its own temporary buffer ref, so the companion remains valid until
  * the rear sample lifecycle releases this qdata. */
 set_data(rear_buffer,paired_key,front_buffer,(void(*)(void*))unref_buffer);
 return 0;
}
void *a5_front_mirror_sample(void *sample) {
 pthread_once(&once,init);
 if(!available||!sample)return NULL;
 void *caps=get_caps(sample),*buffer=get_buffer(sample),*output=NULL,*result=NULL;
 if(!caps||!buffer)return NULL;
 void *st=get_structure(caps,0);int w=0,h=0;
 const char *fmt=st?get_string(st,"format"):NULL;
 if(!fmt||strcmp(fmt,"RGBA")||!get_int(st,"width",&w)||!get_int(st,"height",&h))return NULL;
 if(!((h==720&&(w==960||w==1280))||(w==1280&&h==960)||(w==640&&h==480))){
  const unsigned widths[]={640,960,1280};
  int supported=0;
  for(unsigned i=0;i<sizeof(widths)/sizeof(widths[0]);i++){
   for(A5PhotoCrop crop=A5_PHOTO_SQUARE;crop<=A5_PHOTO_SCOPE;crop++){
    A5Nv12Window roi=a5_photo_preview_window(widths[i],widths[i]*3/4,crop);
    if(w==(int)roi.width&&h==(int)roi.height)supported=1;
   }
  }
  if(!supported)return NULL;
 }
 VideoMeta *vm=get_meta(buffer);
 if(!vm||vm->n_planes!=1||vm->width!=(unsigned)w||vm->height!=(unsigned)h||vm->stride[0]!=w*4)return NULL;
 Map src={0},dst={0};int sm=0,dm=0;size_t bytes=(size_t)w*h*4;
 if(!(sm=map_buffer(buffer,&src,1))||vm->offset[0]>src.size||bytes>src.size-vm->offset[0])goto done;
 output=allocate(NULL,bytes,NULL);
 if(!output||!(dm=map_buffer(output,&dst,2))||dst.size<bytes)goto done;
 for(int y=0;y<h;y++){
  const uint32_t *in=(const uint32_t*)((const uint8_t*)src.data+vm->offset[0]+(size_t)y*vm->stride[0]);
  uint32_t *out=(uint32_t*)((uint8_t*)dst.data+(size_t)y*w*4);
  for(int x=0;x<w;x++)out[x]=in[w-1-x];
 }
 unmap_buffer(output,&dst);dm=0;
 if(!copy_into(output,buffer,3,0,(size_t)-1))goto done;
 size_t offsets[4]={0};int strides[4]={w*4,0,0,0};
 if(!add_meta(output,0,format_value("RGBA"),(unsigned)w,(unsigned)h,1,offsets,strides))goto done;
 result=new_sample(output,caps,get_segment(sample),NULL);
done:
 if(dm)unmap_buffer(output,&dst);
 if(sm)unmap_buffer(buffer,&src);
 if(output)unref_buffer(output);
 if(result)atomic_fetch_add(&mirrored,1);else atomic_fetch_add(&failures,1);
 return result;
}
void a5_front_release_sample(void *sample) {if(sample&&unref_sample)unref_sample(sample);}

/* Called by a transparent variadic ABI bridge. Only this exact same-firmware
 * native front callsite is a known four-argument invocation. All other calls
 * tail-forward their original GP/FP/stack arguments without interpretation. */
__attribute__((visibility("hidden")))
void *a5_front_signal_dispatch(void *object,const char *signal,void *sample,void *return_value,void *caller) {
 pthread_once(&emit_once,init_emit);
 int saved=errno;
 int omitted=omit_endpoint(object,signal,sample,return_value,caller);
 errno=saved;
 if(omitted)return NULL;
 /* The photo detail preview uses a smaller RGB sample for the two LCDs.
  * Keep the native, ungraded NV12 sample on the exact RLV action signal. */
 if(available&&native_display&&remote_source&&caller==(char*)native_display+0x590&&
    signal&&!strcmp(signal,"push-sample")&&return_value&&object){
  char *name=object_name(object);
  int remote=name&&!strcmp(name,"rlv_src");
  if(name)free_string(name);
  if(remote){emit(object,signal,remote_source,return_value);return NULL;}
 }
 if(!available||!native_display||caller!=(char*)native_display+0x384)return (void*)emit;
 if(!signal||strcmp(signal,"push-sample")||!sample||!return_value||access("/run/a5-2x/front-mirror.disabled",F_OK)==0)return (void*)emit;
 void *buffer=get_buffer(sample);
 if(!buffer||get_data(buffer,owned_key)!=(void*)(uintptr_t)1)return (void*)emit;
 char *name=object_name(object);int front=name&&!strcmp(name,"lv_rear_src");if(name)free_string(name);
 if(!front)return (void*)emit;
 atomic_fetch_add(&dispatches,1);
 void *paired=get_data(buffer,paired_key);
 void *replacement=paired?new_sample(paired,get_caps(sample),get_segment(sample),NULL):a5_front_mirror_sample(sample);
 if(!replacement)return (void*)emit;
 if(paired)atomic_fetch_add(&paired_consumed,1);
 emit(object,signal,replacement,return_value);
 unref_sample(replacement);
 return NULL;
}
int a5_front_mirror_stats(char *text,size_t size) {
 return snprintf(text,size,"{\"cloned\":%lu,\"legacy_cloned\":%lu,\"paired_consumed\":%lu,\"failures\":%lu,\"dispatches\":%lu}",
  atomic_load(&mirrored),atomic_load(&mirrored),atomic_load(&paired_consumed),atomic_load(&failures),atomic_load(&dispatches));
}
