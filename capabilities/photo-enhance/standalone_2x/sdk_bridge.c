/* Existing accepted packet/display-copy boundaries, Foundation-owned forwarding.
 * No third-party library is loaded in this process. This candidate's boot policy
 * never creates the enable hint. Session setup/all scratch allocation is control
 * plane; unavailable/busy/failed adapters preserve the existing pipeline output.
 */
#define _GNU_SOURCE
#include "sdk_bridge.h"
#include "a5_adapters.h"
#include "jpeg_packet.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#define SDK_LIMIT (16u*1024u*1024u)
#ifndef A5_SDK_HINT
#define A5_SDK_HINT "/run/a5-2x/sdk/preview-session.enabled"
#endif
#ifndef A5_SDK_LIBRARY
#define A5_SDK_LIBRARY "/data/local/a5-2x/foundation/liba5_foundation_slots.so"
#endif
#ifndef A5_SDK_SOCKET
#define A5_SDK_SOCKET "/run/a5-2x/sdk/preview-session.sock"
#endif
static uint64_t preview_deadline;
static struct {
 void *library; A5FoundationSession *session;
 A5FoundationSession *(*open)(const char*);void (*close)(A5FoundationSession*);
 int (*preview)(A5FoundationSession*,const A5AdapterFrame*,uint8_t*,size_t,A5AdapterResult*);
 int (*jpeg)(A5FoundationSession*,A5JpegRequest*,unsigned);
 uint8_t *scratch,*input; _Atomic int ready;
} sdk;
static pthread_mutex_t sdk_lock=PTHREAD_MUTEX_INITIALIZER;
static uint64_t now_ns(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;return (uint64_t)t.tv_sec*1000000000ULL+t.tv_nsec;}
static int enabled_hint(void){
 int fd=open(A5_SDK_HINT,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);if(fd<0)return 0;
 struct stat st;char value[256]={0};
 int valid=!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_uid==geteuid()&&(st.st_mode&0777)==0600&&st.st_size>0&&st.st_size<(off_t)sizeof(value);
 if(valid)valid=read(fd,value,(size_t)st.st_size)==st.st_size;close(fd);if(!valid)return 0;
#ifdef A5_SDK_ALL_SLOTS_TEST_ONLY
 /* Compiled ONLY by host fixture tests, never by the package build. */
 if(st.st_size==2&&!memcmp(value,"1\n",2)){preview_deadline=UINT64_MAX;return 1;}
#endif
 char boot[64]={0},hash[65]={0},extra=0;long long expires=0;
 if(sscanf(value,"A5PREVIEW1 %63s %lld %64s %c",boot,&expires,hash,&extra)!=3||strlen(hash)!=64)return 0;
 for(unsigned i=0;i<64;i++)if(!((hash[i]>='a'&&hash[i]<='f')||(hash[i]>='0'&&hash[i]<='9')))return 0;
#ifndef A5_SDK_BOOT_FILE
#define A5_SDK_BOOT_FILE "/proc/sys/kernel/random/boot_id"
#endif
 int bid=open(A5_SDK_BOOT_FILE,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);if(bid<0)return 0;
 char actual[64]={0};ssize_t n=read(bid,actual,63);close(bid);if(n<=0)return 0;actual[strcspn(actual,"\r\n")]=0;
 time_t now=time(NULL);if(strcmp(actual,boot)||expires<=now||expires-now>300)return 0;
 preview_deadline=now_ns()+(uint64_t)(expires-now)*1000000000ULL;return 1;
}

int a5_sdk_control_rebind(void){
 if(!enabled_hint())return A5_ENOSYS;
 pthread_mutex_lock(&sdk_lock);sdk.ready=0;
 if(sdk.session&&sdk.close){sdk.close(sdk.session);sdk.session=NULL;}
 if(!sdk.library)sdk.library=dlopen(A5_SDK_LIBRARY,RTLD_NOW|RTLD_LOCAL);
 if(!sdk.library)goto fail;
 sdk.open=dlsym(sdk.library,"a5_foundation_open");sdk.close=dlsym(sdk.library,"a5_foundation_close");
 sdk.preview=dlsym(sdk.library,"a5_adapter_preview");sdk.jpeg=dlsym(sdk.library,"a5_foundation_jpeg_budget");
 if(!sdk.open||!sdk.close||!sdk.preview||!sdk.jpeg)goto fail;
 if(!sdk.scratch)sdk.scratch=malloc(SDK_LIMIT);if(!sdk.input)sdk.input=malloc(SDK_LIMIT);
 if(!sdk.scratch||!sdk.input)goto fail;
 sdk.session=sdk.open(A5_SDK_SOCKET);sdk.ready=sdk.session!=NULL;
 pthread_mutex_unlock(&sdk_lock);return sdk.ready?0:A5_ENOSYS;
 fail:pthread_mutex_unlock(&sdk_lock);return A5_ENOSYS;
}
void a5_sdk_control_detach(void){
 pthread_mutex_lock(&sdk_lock);sdk.ready=0;
 if(sdk.session&&sdk.close){sdk.close(sdk.session);sdk.session=NULL;}
 pthread_mutex_unlock(&sdk_lock);
}
__attribute__((constructor)) static void sdk_prepare(void){(void)a5_sdk_control_rebind();}
__attribute__((destructor)) static void sdk_release(void){
 /* Process teardown must not wait on an interrupted native callback. */
 sdk.ready=0;if(pthread_mutex_trylock(&sdk_lock))return;
 if(sdk.session&&sdk.close)sdk.close(sdk.session);free(sdk.scratch);free(sdk.input);
 if(sdk.library)dlclose(sdk.library);pthread_mutex_unlock(&sdk_lock);
}

void a5_sdk_display_copy(uint8_t *data,size_t size,unsigned width,unsigned height,unsigned display){
 if(!sdk.ready||now_ns()>=preview_deadline||!data||size>SDK_LIMIT||pthread_mutex_trylock(&sdk_lock))return;
 A5AdapterFrame frame={1,A5_ADAPTER_ROLE_DISPLAY_COPY,display,A5_ADAPTER_STATE_LIVE,width,height,A5_PIXEL_RGBA,data,size,(size_t)width*4};
 A5AdapterResult result={0};
 if(!sdk.preview(sdk.session,&frame,sdk.scratch,SDK_LIMIT,&result)&&result.applied&&result.size==size&&result.data==sdk.scratch)memcpy(data,sdk.scratch,size);
 pthread_mutex_unlock(&sdk_lock);
}
#ifdef A5_SDK_ALL_SLOTS_TEST_ONLY
static void release_sdk_buffer(void *data,void *unused){(void)unused;void(*unref)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_unref");if(unref)unref(data);}
#endif
void *a5_sdk_jpeg_packet(void *sample,void *original){
#ifndef A5_SDK_ALL_SLOTS_TEST_ONLY
 (void)sample;return original; /* Phase B v1 cannot enable JPEG, even with a forged legacy hint. */
#else
 if(!sdk.ready||!original||pthread_mutex_trylock(&sdk_lock))return original;
 uint64_t deadline=now_ns()+80000000ULL;
 void *result=original;void *replacement=NULL;uint8_t *packed=NULL;size_t count=0;
 size_t (*getsize)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_get_size");
 size_t (*extract)(void*,size_t,void*,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_extract");
 void *(*allocate)(void*,size_t,void*)=dlsym(RTLD_DEFAULT,"gst_buffer_new_allocate");
 size_t (*fill)(void*,size_t,const void*,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_fill");
 int (*metadata)(void*,void*,int,size_t,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_copy_into");
 void (*unref)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_unref");
 void (*weak)(void*,void*,void*)=dlsym(RTLD_DEFAULT,"gst_mini_object_weak_ref");
 if(!sample||!getsize||!extract||!allocate||!fill||!metadata||!unref||!weak||now_ns()>=deadline)goto done;
 count=getsize(original);if(!count||count>SDK_LIMIT||extract(original,0,sdk.input,count)!=count)goto done;
 A5JpegPart parts[3];if(now_ns()>=deadline||a5_packet_parse(sdk.input,count,parts))goto done;
 /* Do not silently drop padding/trailers/side metadata accepted by the legacy parser. */
 if(parts[0].data!=sdk.input+24||parts[1].data!=parts[0].data+parts[0].size||parts[2].data!=parts[1].data+parts[1].size||parts[2].data+parts[2].size!=sdk.input+count)goto done;
 size_t used=0;int changed=0;
 for(unsigned i=0;i<3;i++){
  uint64_t now=now_ns();if(!now||now>=deadline||used>=SDK_LIMIT)goto done;
  unsigned remaining=(unsigned)((deadline-now)/1000000ULL);if(!remaining)goto done;if(remaining>80)remaining=80;
  const char *meta=i==0?"{\"image\":\"main\"}":i==1?"{\"image\":\"thumbnail\"}":"{\"image\":\"screen\"}";
  A5JpegRequest request={1,parts[i].width,parts[i].height,parts[i].data,parts[i].size,meta,sdk.scratch+used,SDK_LIMIT-used,0};
  int rc=sdk.jpeg(sdk.session,&request,remaining);
  if(rc!=0)goto done;
  if(request.out_size){
   unsigned w=0,h=0;
   if(request.out_size>SDK_LIMIT-used||a5_jpeg_info(sdk.scratch+used,request.out_size,&w,&h)||w!=parts[i].width||h!=parts[i].height)goto done;
   parts[i].data=sdk.scratch+used;parts[i].size=request.out_size;used+=request.out_size;changed=1;
  }
 }
 if(!changed||now_ns()>=deadline||a5_packet_build(parts,&packed,&count)||count>SDK_LIMIT||now_ns()>=deadline)goto done;
 replacement=allocate(NULL,count,NULL);
 if(!replacement||now_ns()>=deadline||fill(replacement,0,packed,count)!=count||now_ns()>=deadline||!metadata(replacement,original,7,0,(size_t)-1)||now_ns()>=deadline)goto done;
 weak(sample,(void*)release_sdk_buffer,replacement);
 if(now_ns()<deadline)result=replacement;
 replacement=NULL; /* sample owns the weak-ref cleanup, including a late rejection */
 done:if(replacement&&unref)unref(replacement);free(packed);pthread_mutex_unlock(&sdk_lock);return result;
#endif
}
