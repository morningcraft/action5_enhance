/* Isolated CPU encoder, copied from the T-119 accepted path.
 * Only called by the camera-local child, never initialized in qmmf-server. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <errno.h>
static pthread_mutex_t encode_lock=PTHREAD_MUTEX_INITIALIZER;
static void logline(const char *fmt,...) {(void)fmt;}
#define ENABLE "/run/a5-2x/encoder-only"
static void *encode_buffer_size(void *caps,void *input,int width,int height) {
    void *gst=dlopen("libgstreamer-1.0.so.0",RTLD_NOW|RTLD_GLOBAL);
    void *app=dlopen("libgstapp-1.0.so.0",RTLD_NOW|RTLD_GLOBAL);
    if(!gst||!app)return NULL;
    void *(*parse)(const char*,void**)=dlsym(gst,"gst_parse_launch");
    void *(*get)(void*,const char*)=dlsym(gst,"gst_bin_get_by_name");
    void (*setcaps)(void*,void*)=dlsym(app,"gst_app_src_set_caps");
    int (*push)(void*,void*)=dlsym(app,"gst_app_src_push_buffer");
    void *(*pull)(void*,uint64_t)=dlsym(app,"gst_app_sink_try_pull_sample");
    int (*state)(void*,int)=dlsym(gst,"gst_element_set_state");
    void *(*ref)(void*)=dlsym(gst,"gst_buffer_ref");
    void *(*getbuffer)(void*)=dlsym(gst,"gst_sample_get_buffer");
    void (*sunref)(void*)=dlsym(gst,"gst_sample_unref");
    void (*unref)(void*)=dlsym(gst,"gst_object_unref");
    size_t (*size)(void*)=dlsym(gst,"gst_buffer_get_size");
    size_t (*extract)(void*,size_t,void*,size_t)=dlsym(gst,"gst_buffer_extract");
    if(!parse||!get||!setcaps||!push||!pull||!state||!ref||!getbuffer||!sunref||!unref||!size||!extract)return NULL;
    pthread_mutex_lock(&encode_lock);
    void *error=NULL,*result=NULL;char description[512];
    if(width&&height)snprintf(description,sizeof(description),"appsrc name=a5_encode_src is-live=false format=time ! videoscale ! video/x-raw,format=NV12,width=%d,height=%d ! jpegenc quality=%d ! appsink name=a5_encode_sink sync=false async=false max-buffers=1",width,height,width<=320?80:85);
    else snprintf(description,sizeof(description),"appsrc name=a5_encode_src is-live=false format=time ! jpegenc quality=95 ! appsink name=a5_encode_sink sync=false async=false max-buffers=1");
    void *p=parse(description,&error);
    if(p&&!error) {
        void *src=get(p,"a5_encode_src"),*sink=get(p,"a5_encode_sink");
        setcaps(src,caps);
        if(state(p,4)!=0 && push(src,ref(input))==0) {
            void *sample=pull(sink,5000000000ULL);
            if(sample) {
                void *b=getbuffer(sample);unsigned char magic[2]={0};extract(b,0,magic,2);
                if(magic[0]==0xff&&magic[1]==0xd8){result=ref(b);logline("EXTERNAL_JPEG bytes=%zu",size(b));}
                sunref(sample);
            }
        }
        state(p,1);unref(src);unref(sink);unref(p);
    }
    if(!result){unlink(ENABLE);logline("DISARM external JPEG encode failed");}
    pthread_mutex_unlock(&encode_lock);
    return result;
}
static void *encode_buffer(void *caps,void *input){return encode_buffer_size(caps,input,0,0);}

/* Isolated-process entry point. Never call GStreamer initialization inside
 * qmmf-server: hand the owned NV12 file to a separate process instead. */
static int encode_file(const char *raw,const char *jpeg,int w,int h,int dw,int dh) {
    if(!raw||!jpeg||w<=0||h<=0||(w&1)||(h&1)||w>8192||h>6144)return 40;
    if((dw||dh)&&(dw<=0||dh<=0||(dw&1)||(dh&1)||dw>w||dh>h))return 54;
    size_t n=(size_t)w*h*3/2;struct stat st;
    int fd=open(raw,O_RDONLY|O_NOFOLLOW);
    if(fd<0)return 41;
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||(uint64_t)st.st_size!=n){close(fd);return 42;}
    void *gst=dlopen("libgstreamer-1.0.so.0",RTLD_NOW|RTLD_GLOBAL);
    if(!gst){close(fd);return 43;}
    void (*init)(int*,char***)=dlsym(gst,"gst_init");
    void *(*allocate)(void*,size_t,void*)=dlsym(gst,"gst_buffer_new_allocate");
    size_t (*fill)(void*,size_t,const void*,size_t)=dlsym(gst,"gst_buffer_fill");
    size_t (*extract)(void*,size_t,void*,size_t)=dlsym(gst,"gst_buffer_extract");
    size_t (*size)(void*)=dlsym(gst,"gst_buffer_get_size");
    void *(*capsfrom)(const char*)=dlsym(gst,"gst_caps_from_string");
    void (*cunref)(void*)=dlsym(gst,"gst_caps_unref");
    void (*bunref)(void*)=dlsym(gst,"gst_buffer_unref");
    if(!init||!allocate||!fill||!extract||!size||!capsfrom||!cunref||!bunref){close(fd);return 44;}
    init(NULL,NULL);void *b=allocate(NULL,n,NULL);unsigned char *block=malloc(1024*1024);
    if(!b||!block){if(b)bunref(b);free(block);close(fd);return 45;}
    size_t pos=0;int result=0;
    while(pos<n) {
        size_t count=n-pos;if(count>1024*1024)count=1024*1024;
        ssize_t got=read(fd,block,count);
        if(got<0&&errno==EINTR)continue;
        if(got<=0||fill(b,pos,block,(size_t)got)!=(size_t)got){result=46;break;}
        pos+=(size_t)got;
    }
    close(fd);free(block);
    char desc[128];snprintf(desc,sizeof(desc),"video/x-raw,format=NV12,width=%d,height=%d,framerate=1/1",w,h);
    void *caps=capsfrom(desc),*encoded=result?NULL:encode_buffer_size(caps,b,dw,dh);
    bunref(b);cunref(caps);
    if(!encoded)return result?result:47;
    size_t count=size(encoded);unsigned char *bytes=malloc(count);
    if(!bytes){bunref(encoded);return 48;}
    if(extract(encoded,0,bytes,count)!=count){free(bytes);bunref(encoded);return 49;}
    bunref(encoded);
    fd=open(jpeg,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);
    if(fd<0){free(bytes);return 50;}
    pos=0;
    while(pos<count) {
        ssize_t wrote=write(fd,bytes+pos,count-pos);
        if(wrote<0&&errno==EINTR)continue;
        if(wrote<=0){result=51;break;}pos+=(size_t)wrote;
    }
    if(!result&&fsync(fd))result=52;
    if(close(fd)&&!result)result=53;
    free(bytes);if(result)unlink(jpeg);return result;
}
int a5_photo_yuv_encode_file(const char *raw,const char *jpeg,int w,int h){return encode_file(raw,jpeg,w,h,0,0);}
int a5_photo_yuv_encode_scaled_file(const char *raw,const char *jpeg,int w,int h,int dw,int dh){return encode_file(raw,jpeg,w,h,dw,dh);}

