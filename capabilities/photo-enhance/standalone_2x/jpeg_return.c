/* One-shot JPEG return at the already verified vendor new-sample callback.
 * Keeps the stock photo graph/caps and source pixels. Failure returns the
 * original JPEG. CPU encoding is in a separate process with no DJI preload.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <spawn.h>
#include <signal.h>
#include <errno.h>
#include <stdarg.h>
#include <pthread.h>
#include "jpeg_packet.h"
#include "runtime.h"
#include <sys/file.h>
extern int a5_processed_register_result(uint64_t,const unsigned char*,size_t,A5PhotoCrop,
                                        unsigned,unsigned,const char*) __attribute__((weak));

#define FLAG A5_ACTIVE
#define LOG A5_LOG

static void note(const char *fmt,...) {
 FILE *f=fopen(LOG,"a");if(!f)return;struct timespec t;clock_gettime(CLOCK_REALTIME,&t);
 fprintf(f,"%ld.%03ld ",(long)t.tv_sec,t.tv_nsec/1000000);
 va_list a;va_start(a,fmt);vfprintf(f,fmt,a);va_end(a);fputc('\n',f);fclose(f);
}
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static int dimensions(const unsigned char *p,size_t n,int w,int h) {
 if(n<4||p[0]!=255||p[1]!=216)return 0;
 size_t at=2;
 while(at+4<=n) {
  if(p[at++]!=255)return 0;while(at<n&&p[at]==255)at++;
  if(at>=n)return 0;unsigned marker=p[at++];
  if(marker==0xd9||marker==0xda)return 0;
  if(marker==1||(marker>=0xd0&&marker<=0xd7))continue;
  if(at+2>n)return 0;size_t len=((size_t)p[at]<<8)|p[at+1];
  if(len<2||len>n-at)return 0;
  if(marker==0xc0||marker==0xc2)return len>=8&&p[at+2]==8&&(((int)p[at+3]<<8)|p[at+4])==h&&(((int)p[at+5]<<8)|p[at+6])==w;
  at+=len;
 }
 return 0;
}
static void *file_buffer(const char *path,void *original,int w,int h) {
 int fd=open(path,O_RDONLY|O_NOFOLLOW);struct stat st;
 if(fd<0)return NULL;
 if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<16||st.st_size>128*1024*1024){close(fd);return NULL;}
 size_t n=(size_t)st.st_size,pos=0;unsigned char *bytes=malloc(n);if(!bytes){close(fd);return NULL;}
 while(pos<n){ssize_t r=read(fd,bytes+pos,n-pos);if(r<0&&errno==EINTR)continue;if(r<=0)break;pos+=(size_t)r;}
 close(fd);void *result=NULL;
 void *(*allocate)(void*,size_t,void*)=dlsym(RTLD_DEFAULT,"gst_buffer_new_allocate");
 size_t (*fill)(void*,size_t,const void*,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_fill");
 int (*metadata)(void*,void*,int,size_t,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_copy_into");
 void (*unref)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_unref");
 if(pos==n&&dimensions(bytes,n,w,h)&&allocate&&fill&&unref) {
  result=allocate(NULL,n,NULL);
  if(result&&(fill(result,0,bytes,n)!=n||(original&&(!metadata||!metadata(result,original,7,0,(size_t)-1))))){unref(result);result=NULL;}
 }
 free(bytes);return result;
}
static void release(void *data,void *unused){(void)unused;void(*f)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_unref");if(f)f(data);}
static int backup_original(const char *path,void *buffer) {
 size_t (*size)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_get_size");
 size_t (*extract)(void*,size_t,void*,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_extract");
 if(!size||!extract)return 1;size_t n=size(buffer);if(!n||n>128*1024*1024)return 2;
 int fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd<0)return 3;
 unsigned char *part=malloc(1024*1024);size_t pos=0;int rc=part?0:4;
 while(!rc&&pos<n) {
  size_t count=n-pos;if(count>1024*1024)count=1024*1024;
  if(extract(buffer,pos,part,count)!=count){rc=5;break;}
  size_t sent=0;
  while(sent<count){ssize_t w=write(fd,part+sent,count-sent);if(w<0&&errno==EINTR)continue;if(w<=0){rc=6;break;}sent+=(size_t)w;}
  pos+=sent;
 }
 if(!rc&&fsync(fd))rc=7;if(close(fd)&&!rc)rc=8;
 free(part);if(rc)unlink(path);return rc;
}
static unsigned char *load_blob(const char *path,size_t *count) {
 int fd=open(path,O_RDONLY|O_NOFOLLOW);struct stat s;
 if(fd<0)return NULL;
 if(fstat(fd,&s)||!S_ISREG(s.st_mode)||s.st_size<=0||s.st_size>128*1024*1024){close(fd);return NULL;}
 *count=(size_t)s.st_size;unsigned char *p=malloc(*count);size_t at=0;
 if(p)while(at<*count){ssize_t n=read(fd,p+at,*count-at);if(n<0&&errno==EINTR)continue;if(n<=0)break;at+=(size_t)n;}
 close(fd);if(at!=*count){free(p);return NULL;}return p;
}
static void *packet_buffer(const char *stock,const char *main,void *original,
                           A5PhotoGeometry geometry,int rebuild,uint64_t token,A5PhotoCrop crop,
                           const char *description) {
 size_t oldn=0,newn=0,n=0;unsigned char *old=load_blob(stock,&oldn),*jpeg=load_blob(main,&newn),*packed=NULL;void *b=NULL;
 size_t tn=0,sn=0;unsigned char *thumb=NULL,*screen=NULL;
 unsigned w=geometry.window.width,h=geometry.window.height;
 int rc=!old||!jpeg?40:0;
 if(!rc&&rebuild) {
  char name[320];snprintf(name,sizeof(name),"%s.thumb.jpg",main);thumb=load_blob(name,&tn);
  snprintf(name,sizeof(name),"%s.screen.jpg",main);screen=load_blob(name,&sn);
  A5JpegPart parts[3];unsigned mw=0,mh=0,tw=0,th=0,sw=0,sh=0;
  rc=a5_packet_parse(old,oldn,parts);
  if(!rc&&(!thumb||!screen||a5_jpeg_info(jpeg,newn,&mw,&mh)||mw!=w||mh!=h||
     a5_jpeg_info(thumb,tn,&tw,&th)||tw!=geometry.thumb_width||th!=geometry.thumb_height||
     a5_jpeg_info(screen,sn,&sw,&sh)||sw!=geometry.screen_width||sh!=geometry.screen_height))rc=41;
  if(!rc){parts[0]=(A5JpegPart){jpeg,newn,mw,mh};parts[1]=(A5JpegPart){thumb,tn,tw,th};parts[2]=(A5JpegPart){screen,sn,sw,sh};rc=a5_packet_build(parts,&packed,&n);}
 } else if(!rc)rc=a5_packet_replace_main(old,oldn,jpeg,newn,w,h,&packed,&n);
 void *(*allocate)(void*,size_t,void*)=dlsym(RTLD_DEFAULT,"gst_buffer_new_allocate");
 size_t (*fill)(void*,size_t,const void*,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_fill");
 int (*metadata)(void*,void*,int,size_t,size_t)=dlsym(RTLD_DEFAULT,"gst_buffer_copy_into");
 void (*unref)(void*)=dlsym(RTLD_DEFAULT,"gst_buffer_unref");
 if(!rc&&allocate&&fill&&metadata&&unref) {
  b=allocate(NULL,n,NULL);
  if(b&&(fill(b,0,packed,n)!=n||!metadata(b,original,7,0,(size_t)-1))){unref(b);b=NULL;}
 }
 if(b&&token&&(crop!=A5_PHOTO_FULL||description)) {
  int registered=a5_processed_register_result&&
      a5_processed_register_result(token,jpeg,newn,crop,w,h,description);
  if(!registered&&crop!=A5_PHOTO_FULL&&!a5_photo_is_2x(crop)){unref(b);b=NULL;rc=42;}
 }
 note("RETURN_PACKET result=%d crop2x=%d bytes=%zu main=%zu original=%zu crop=%u",rc,a5_photo_is_2x(crop),n,newn,oldn,(unsigned)crop);
 free(old);free(jpeg);free(thumb);free(screen);free(packed);return b;
}
static int source_ready(const A5Job *j) {
 struct stat st;
 return !lstat(j->raw,&st)&&S_ISREG(st.st_mode)&&
        st.st_size==(off_t)a5_photo_nv12_bytes(a5_job_geometry(j));
}
static int wait_early(const A5Job *j,double deadline) {
 char path[288];snprintf(path,sizeof(path),"%s.encode.status",j->raw);
 while(now()<deadline&&access(FLAG,F_OK)==0) {
  int fd=open(path,O_RDONLY|O_NOFOLLOW);
  if(fd>=0) {
   struct stat st;char value[96]={0};ssize_t n=-1;
   if(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_size>0&&st.st_size<95)n=read(fd,value,sizeof(value)-1);
   close(fd);unsigned long long token=0;int rc=-1;char extra=0;
   if(n<=0||sscanf(value,"%llu %d %c",&token,&rc,&extra)!=2||token!=j->token)return 203;
   return rc==0?0:204;
  }
  if(errno!=ENOENT)return 205;usleep(5000);
 }
 return 206;
}
static int applied_lut_description(const A5Job *job,char *out,size_t capacity) {
 if(!job->lut_id||!job->lut_strength)return 0;
 char path[256],expected[64],actual[64];
 snprintf(path,sizeof(path),"%s.lut.applied",job->raw);
 int count=snprintf(expected,sizeof(expected),"%llu %u %u\n",
                    (unsigned long long)job->token,job->lut_id,job->lut_strength);
 int fd=open(path,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
 if(fd<0)return 0;
 struct stat st;
 int matched=count>0&&count<(int)sizeof(actual)&&!fstat(fd,&st)&&S_ISREG(st.st_mode)&&
             st.st_size==count&&read(fd,actual,sizeof(actual))==count&&!memcmp(actual,expected,count);
 close(fd);
 if(!matched)return 0;
 A5CatalogEntry entry={0};
 if(!a5_catalog_lookup(job->lut_id,&entry)||!entry.name[0])return 0;
 int n=snprintf(out,capacity,"照片 LUT · %s · %u%%",entry.name,job->lut_strength);
 return n>0&&(size_t)n<capacity;
}
static int encode(const char *raw,const char *jpeg,double deadline,int crop2x,
                  unsigned width,unsigned height,const A5PhotoGeometry *geometry) {
 char width_text[16],height_text[16],tw[16],th[16],sw[16],sh[16];
 snprintf(width_text,sizeof(width_text),"%u",width);
 snprintf(height_text,sizeof(height_text),"%u",height);
 snprintf(tw,sizeof(tw),"%u",geometry->thumb_width);
 snprintf(th,sizeof(th),"%u",geometry->thumb_height);
 snprintf(sw,sizeof(sw),"%u",geometry->screen_width);
 snprintf(sh,sizeof(sh),"%u",geometry->screen_height);
 char *argv[24];unsigned argc=0;
 argv[argc++]="/usr/bin/python3";argv[argc++]=A5_HOME "/encode_frame.py";
 argv[argc++]=(char*)raw;argv[argc++]=(char*)jpeg;
 if(crop2x) {
  argv[argc++]="--crop-2x";argv[argc++]="--width";argv[argc++]=width_text;
  argv[argc++]="--height";argv[argc++]=height_text;
 }
 argv[argc++]="--companions";argv[argc++]=tw;argv[argc++]=th;
 argv[argc++]=sw;argv[argc++]=sh;argv[argc]=NULL;
 char *env[]={"PATH=/usr/bin:/bin","HOME=/tmp","LD_LIBRARY_PATH=/usr/lib:/lib","GST_REGISTRY=" A5_RUN "/encoder.registry.bin",NULL};
 pid_t pid;int r=posix_spawn(&pid,argv[0],NULL,NULL,argv,env);if(r)return r;
 while(now()<deadline) {
  int status;pid_t got=waitpid(pid,&status,WNOHANG);
  if(got==pid)return WIFEXITED(status)&&WEXITSTATUS(status)==0?0:100;
  if(got<0&&errno!=EINTR)return 101;
  usleep(10000);
 }
 kill(pid,SIGKILL);while(waitpid(pid,NULL,0)<0&&errno==EINTR){}return 102;
}
/* Request geometry is consumed by the downstream writer hooks, never by
 * changing source caps. The processed JPEG's actual SOF remains authoritative. */
__thread unsigned long long a5_return_token;
__thread int a5_return_zoom;
static void cleanup_job(const A5Job *j) {
 if(access(A5_RUN "/retain-evidence",F_OK)==0)return;
 const char *suffixes[]={"", ".crop2x.nv12", ".return.jpg", ".stock.jpg", ".return.jpg.thumb.jpg", ".return.jpg.screen.jpg", ".encode.status", ".lut.nv12", ".lut.json", ".lut.applied"};
 for(unsigned i=0;i<sizeof(suffixes)/sizeof(*suffixes);i++) {
  char f[320];snprintf(f,sizeof(f),"%s%s",j->raw,suffixes[i]);unlink(f);
 }
}
void *a5_jpeg_return(void *sample,void *original) {
 a5_return_token=0;a5_return_zoom=1;
 if(!a5_photo_feature(A5_FEATURE_JPEG)||access(FLAG,F_OK))return original;
 void *(*caps_fn)(void*)=dlsym(RTLD_DEFAULT,"gst_sample_get_caps");
 void *(*structure)(void*,unsigned)=dlsym(RTLD_DEFAULT,"gst_caps_get_structure");
 const char *(*name)(void*)=dlsym(RTLD_DEFAULT,"gst_structure_get_name");
 int (*integer)(void*,const char*,int*)=dlsym(RTLD_DEFAULT,"gst_structure_get_int");
 void (*weak)(void*,void*,void*)=dlsym(RTLD_DEFAULT,"gst_mini_object_weak_ref");
 if(!caps_fn||!structure||!name||!integer||!weak)return original;
 void *caps=caps_fn(sample),*s=caps?structure(caps,0):NULL;int w=0,h=0;
 if(!s||strcmp(name(s),"image/jpeg")||!integer(s,"width",&w)||!integer(s,"height",&h))return original;
 int guard=open(A5_RUN "/consumer.lock",O_RDWR|O_CREAT|O_NOFOLLOW,0600);
 if(guard<0||flock(guard,LOCK_EX|LOCK_NB)) {
  if(guard>=0)close(guard);note("RETURN_FALLBACK overlapping JPEG callbacks");return original;
 }
 A5Job j={0};void *result=original;int rc=0,consume=0;
 double begin=now(),deadline=begin+4.0;
 int got=a5_job_read(&j);
 if(got!=1){note("RETURN_FALLBACK pending job=%d",got);goto done;}
 A5PhotoGeometry input=a5_photo_input_geometry(a5_job_input_format(&j));
 if(w!=(int)input.window.width||h!=(int)input.window.height) {
  note("RETURN_DEFER token=%llu callback=%dx%d expected-input=%ux%u",
       (unsigned long long)j.token,w,h,input.window.width,input.window.height);
  goto done;
 }
 consume=1;
 A5PhotoCrop crop=a5_job_crop(&j);
 A5PhotoGeometry geometry=a5_job_geometry(&j);
 a5_return_token=j.token;a5_return_zoom=j.zoom;
 if(crop==A5_PHOTO_FULL&&!j.lut_id){note("RETURN_STOCK token=%llu frame=%llu",(unsigned long long)j.token,(unsigned long long)j.frame);goto done;}
 while(now()<deadline&&!source_ready(&j)&&access(FLAG,F_OK)==0)usleep(5000);
 if(!source_ready(&j)||access(FLAG,F_OK)){rc=201;goto failed;}
 char jpeg[288],stock[288];
 snprintf(stock,sizeof(stock),"%s.stock.jpg",j.raw);
 rc=backup_original(stock,original);if(rc)goto failed;
 snprintf(jpeg,sizeof(jpeg),"%s.return.jpg",j.raw);
 rc=(j.reserved&A5_JOB_EARLY)?wait_early(&j,deadline):
     encode(j.raw,jpeg,deadline,1,input.window.width,input.window.height,
             &geometry);if(rc)goto failed;
 char description[160];
 const char *applied=applied_lut_description(&j,description,sizeof(description))?description:NULL;
 result=packet_buffer(stock,jpeg,original,geometry,1,j.token,crop,applied);
 if(!result){result=original;rc=202;goto failed;}
 weak(sample,(void*)release,result);
 note("RETURN_OK token=%llu raw=%s width=%u height=%u lut=%u elapsed_ms=%.2f crop=%u",(unsigned long long)j.token,j.raw,geometry.window.width,geometry.window.height,j.lut_id,(now()-begin)*1000,(unsigned)crop);
 goto done;
failed:
 a5_return_zoom=1;note("RETURN_FALLBACK token=%llu rc=%d; reset to stock",(unsigned long long)j.token,rc);a5_disarm();
done:
 if(consume){unlink(A5_JOB);cleanup_job(&j);}
 flock(guard,LOCK_UN);close(guard);return result;
}

static int packet_selftest(const char *packet,const char *main,int w,int h,int crop2x) {
 void *gst=dlopen("libgstreamer-1.0.so.0",RTLD_NOW|RTLD_GLOBAL);if(!gst)return 1;
 ((void(*)(int*,char***))dlsym(gst,"gst_init"))(NULL,NULL);
 size_t oldn=0;unsigned char *old=load_blob(packet,&oldn);A5JpegPart oldparts[3];
 if(!old||a5_packet_parse(old,oldn,oldparts)){free(old);return 2;}
 void *a=((void*(*)(void*,size_t,void*))dlsym(gst,"gst_buffer_new_allocate"))(NULL,oldn,NULL);
 if(!a){free(old);return 3;}
 ((size_t(*)(void*,size_t,const void*,size_t))dlsym(gst,"gst_buffer_fill"))(a,0,old,oldn);
 A5PhotoGeometry geometry=a5_photo_geometry(A5_PHOTO_FULL);
 geometry.window.width=w;geometry.window.height=h;
 void *b=packet_buffer(packet,main,a,geometry,crop2x,0,crop2x?A5_PHOTO_2X:A5_PHOTO_FULL,NULL);if(!b){((void(*)(void*))dlsym(gst,"gst_buffer_unref"))(a);free(old);return 4;}
 void *sample=((void*(*)(void*,void*,void*,void*))dlsym(gst,"gst_sample_new"))(a,NULL,NULL,NULL);
 ((void(*)(void*,void*,void*))dlsym(gst,"gst_mini_object_weak_ref"))(sample,(void*)release,b);
 void *held=((void*(*)(void*))dlsym(gst,"gst_buffer_ref"))(b);
 ((void(*)(void*,void*))dlsym(gst,"gst_sample_set_buffer"))(sample,NULL);
 ((void(*)(void*))dlsym(gst,"gst_sample_unref"))(sample);
 size_t n=((size_t(*)(void*))dlsym(gst,"gst_buffer_get_size"))(held);unsigned char *out=malloc(n);int rc=5;
 if(out&&((size_t(*)(void*,size_t,void*,size_t))dlsym(gst,"gst_buffer_extract"))(held,0,out,n)==n) {
  A5JpegPart parts[3];rc=a5_packet_parse(out,n,parts);
  if(!rc&&(parts[0].width!=(unsigned)w||parts[0].height!=(unsigned)h||parts[1].width!=160||parts[1].height!=120||parts[2].width!=960||parts[2].height!=720))rc=6;
  if(!rc&&!crop2x&&(parts[1].size!=oldparts[1].size||parts[2].size!=oldparts[2].size||memcmp(parts[1].data,oldparts[1].data,parts[1].size)||memcmp(parts[2].data,oldparts[2].data,parts[2].size)))rc=7;
 }
 free(out);free(old);((void(*)(void*))dlsym(gst,"gst_buffer_unref"))(held);((void(*)(void*))dlsym(gst,"gst_buffer_unref"))(a);
 note("RETURN_PACKET_SELFTEST rc=%d bytes=%zu",rc,n);return rc;
}
int a5_jpeg_packet_return_selftest(const char *packet,const char *main,int w,int h){return packet_selftest(packet,main,w,h,0);}
int a5_jpeg_packet_return_2x_selftest(const char *packet,const char *main,int w,int h){return packet_selftest(packet,main,w,h,1);}

/* Isolated reference/lifetime test using real JPEG files; no camera calls. */
int a5_jpeg_return_selftest(const char *before,const char *after,int w,int h) {
 void *gst=dlopen("libgstreamer-1.0.so.0",RTLD_NOW|RTLD_GLOBAL);if(!gst)return 1;
 void (*init)(int*,char***)=dlsym(gst,"gst_init");init(NULL,NULL);
 void *a=file_buffer(before,NULL,w,h);if(!a)return 2;
 void *b=file_buffer(after,a,w,h);if(!b){((void(*)(void*))dlsym(gst,"gst_buffer_unref"))(a);return 3;}
 void *(*sample_new)(void*,void*,void*,void*)=dlsym(gst,"gst_sample_new");
 void (*weak)(void*,void*,void*)=dlsym(gst,"gst_mini_object_weak_ref");
 void *sample=sample_new(a,NULL,NULL,NULL);weak(sample,(void*)release,b);
 void *held=((void*(*)(void*))dlsym(gst,"gst_buffer_ref"))(b);
 ((void(*)(void*,void*))dlsym(gst,"gst_sample_set_buffer"))(sample,NULL);
 ((void(*)(void*))dlsym(gst,"gst_sample_unref"))(sample);
 size_t n=((size_t(*)(void*))dlsym(gst,"gst_buffer_get_size"))(held);unsigned char magic[2]={0};
 ((size_t(*)(void*,size_t,void*,size_t))dlsym(gst,"gst_buffer_extract"))(held,0,magic,2);
 ((void(*)(void*))dlsym(gst,"gst_buffer_unref"))(held);
 ((void(*)(void*))dlsym(gst,"gst_buffer_unref"))(a);
 note("RETURN_SELFTEST JPEG lifetime bytes=%zu",n);return n>16&&magic[0]==255&&magic[1]==216?0:4;
}
