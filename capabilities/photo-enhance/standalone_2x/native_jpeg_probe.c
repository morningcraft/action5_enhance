/* Read-only request/format observation at the ORIGINAL hardware JPEG node.
 * No format, graph, request, buffer, or pixel changes. Four verified vtable
 * slots are changed only in process memory and disappear on service restart.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <sys/mman.h>
#include <sys/uio.h>
#include <unistd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#include <stdlib.h>
#include <fcntl.h>
#include <errno.h>
#include <spawn.h>
#include <sys/wait.h>
#include <signal.h>
#include "nv12_frame.h"
#include "roi_copy.h"
#include "runtime.h"

#define FLAG A5_ACTIVE
#define LOG A5_LOG
static __thread int entering;
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static int patched;
static int (*cache_op)(int,int,int);
static void *original[4];
static const unsigned slots[4]={0x98,0x120,0xa8,0x240};
static const char *symbols[4]={
 "_ZN4CamX11JPEGEncNode24ProcessingNodeInitializeEPKNS_19NodeCreateInputDataEPNS_20NodeCreateOutputDataE",
 "_ZThn8_N4CamX11JPEGEncNode24ProcessingNodeInitializeEPKNS_19NodeCreateInputDataEPNS_20NodeCreateOutputDataE",
 "_ZN4CamX11JPEGEncNode21ExecuteProcessRequestEPNS_25ExecuteProcessRequestDataE",
 "_ZThn8_N4CamX11JPEGEncNode21ExecuteProcessRequestEPNS_25ExecuteProcessRequestDataE"};
static void logline(const char *fmt,...) {
 FILE *f=fopen(LOG,"a");if(!f)return;
 struct timespec ts;clock_gettime(CLOCK_REALTIME,&ts);
 fprintf(f,"%ld.%03ld ",(long)ts.tv_sec,ts.tv_nsec/1000000);
 va_list ap;va_start(ap,fmt);vfprintf(f,fmt,ap);va_end(ap);fputc('\n',f);fclose(f);
}
static int readmem(const void *source,void *out,size_t size) {
 struct iovec local={out,size},remote={(void*)source,size};
 return source&&process_vm_readv(getpid(),&local,1,&remote,1,0)==(ssize_t)size;
}
typedef struct {void *bytes;size_t size;uint64_t frame,token;uint32_t w,h,lut_id,lut_strength;A5PhotoCrop crop;A5PhotoGeometry geometry;char path[192];} OwnedFrame;
/* The camera-local guard checks the current native Burst/format state for
 * this token before pixels are copied. This avoids a stale polling window
 * when a native menu switches from single to Burst immediately before capture. */
static int reply_matches(const char *path,A5LutSetting wanted,A5PhotoLutFormat format) {
 char text[64]={0},extra=0;struct stat st;unsigned id=0,strength=0,reply_format=0;
 int fd=open(path,O_RDONLY|O_NOFOLLOW);if(fd<0)return 0;
 ssize_t n=-1;
 if(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_size>0&&st.st_size<(off_t)sizeof(text))n=read(fd,text,sizeof(text)-1);
 close(fd);
 return n>0&&sscanf(text,"%u %u %u %c",&id,&strength,&reply_format,&extra)==3&&
        id==wanted.id&&strength==wanted.strength&&reply_format==(unsigned)format;
}
static A5LutSetting lut_snapshot(uint64_t token,A5PhotoLutFormat format,int *format_confirmed) {
 A5LutSetting none={0,60},wanted=none;
 const int legacy=format==A5_PHOTO_LUT_L43;
 const int check_format=legacy&&!a5_photo_feature(A5_FEATURE_JPEG_RAW);
 *format_confirmed=!check_format;
 if(check_format&&!a5_eligible())return none;
 if(a5_photo_feature(A5_FEATURE_LUT))wanted=a5_lut_selected();
 if((wanted.id&&!a5_catalog_is_visible(wanted.id))||access(A5_LUT_ERROR,F_OK)==0)wanted=none;
 /* Stock M/L formats have no crop-only fallback: with LUT off they must
  * remain wholly native and create neither a token nor a pending job. */
 if(!legacy&&!wanted.id)return none;
 if(!wanted.id&&!check_format)return none;
 char req[256],part[272],reply[256],text[64];
 snprintf(req,sizeof(req),A5_RUN "/photo-lut.request.%llu",(unsigned long long)token);
 snprintf(part,sizeof(part),"%s.part",req);snprintf(reply,sizeof(reply),A5_RUN "/photo-lut.reply.%llu",(unsigned long long)token);
 int fd=open(part,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);
 if(fd<0){if(wanted.id)a5_lut_error("LUT status request IO\n");return none;}
 int n=snprintf(text,sizeof(text),"%u %u\n",wanted.id,wanted.strength);
 int ok=write(fd,text,(size_t)n)==n;if(close(fd))ok=0;
 if(!ok||rename(part,req)){unlink(part);if(wanted.id)a5_lut_error("LUT status request publish\n");return none;}
 uint64_t end=a5_clock_ns()+250000000ULL;A5LutSetting got=none;
 while(a5_clock_ns()<end) {
  if(access(reply,F_OK)==0){
   if(check_format)*format_confirmed=a5_eligible();
   if(reply_matches(reply,wanted,format)&&a5_photo_lut_format()==format) {
    *format_confirmed=1;got=wanted;
   }
   goto done;
  }
  usleep(2000);
 }
 if(wanted.id)a5_lut_error("LUT status timeout\n");
done:
 unlink(req);unlink(reply);return got;
}
static int early_encode(const OwnedFrame *f) {
 char jpeg[288],status[288],token[32],width[16],height[16],lut[16],strength[16];
 char companions[4][16];
 snprintf(jpeg,sizeof(jpeg),"%s.return.jpg",f->path);
 snprintf(status,sizeof(status),"%s.encode.status",f->path);
 snprintf(token,sizeof(token),"%llu",(unsigned long long)f->token);
 snprintf(width,sizeof(width),"%u",f->w);snprintf(height,sizeof(height),"%u",f->h);
 snprintf(lut,sizeof(lut),"%u",f->lut_id);snprintf(strength,sizeof(strength),"%u",f->lut_strength);
 A5PhotoGeometry geometry=f->geometry;
 snprintf(companions[0],sizeof(companions[0]),"%u",geometry.thumb_width);
 snprintf(companions[1],sizeof(companions[1]),"%u",geometry.thumb_height);
 snprintf(companions[2],sizeof(companions[2]),"%u",geometry.screen_width);
 snprintf(companions[3],sizeof(companions[3]),"%u",geometry.screen_height);
 char *argv[]={"/usr/bin/python3",A5_HOME "/encode_frame.py",(char*)f->path,jpeg,"--processed-input","--width",width,"--height",height,"--lut-id",lut,"--strength",strength,"--token",token,"--status",status,
               "--companions",companions[0],companions[1],companions[2],companions[3],NULL};
 char *env[]={"PATH=/usr/bin:/bin","HOME=/tmp","LD_LIBRARY_PATH=/usr/lib:/lib","GST_REGISTRY=" A5_RUN "/encoder.registry.bin",NULL};
 posix_spawn_file_actions_t actions;int rc=posix_spawn_file_actions_init(&actions);
 if(rc)return rc;
 /* No inherited camera/ION/DMA device descriptors in the isolated encoder. */
 rc=posix_spawn_file_actions_addopen(&actions,0,"/dev/null",O_RDONLY,0);
 if(!rc)rc=posix_spawn_file_actions_addopen(&actions,1,"/dev/null",O_WRONLY,0);
 if(!rc)rc=posix_spawn_file_actions_addopen(&actions,2,"/dev/null",O_WRONLY,0);
 if(!rc)rc=posix_spawn_file_actions_addclosefrom_np(&actions,3);
 pid_t pid=0;if(!rc)rc=posix_spawn(&pid,argv[0],&actions,NULL,argv,env);
 posix_spawn_file_actions_destroy(&actions);if(rc)return rc;
 logline("ENCODE_EARLY_BEGIN token=%s pid=%d",token,(int)pid);
 uint64_t deadline=a5_clock_ns()+4000000000ULL;
 while(a5_clock_ns()<deadline) {
  int status_code;pid_t got=waitpid(pid,&status_code,WNOHANG);
  if(got==pid)return WIFEXITED(status_code)&&WEXITSTATUS(status_code)==0?0:100;
  if(got<0&&errno!=EINTR)return 101;
  usleep(5000);
 }
 kill(pid,SIGKILL);while(waitpid(pid,NULL,0)<0&&errno==EINTR){}return 102;
}
static void *write_owned(void *arg) {
 OwnedFrame *f=arg;
 char part[256],done[256];
 snprintf(done,sizeof(done),"%s",f->path);
 snprintf(part,sizeof(part),"%s.part",done);
 int fd=open(part,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600),ok=fd>=0;size_t pos=0;
 while(ok&&pos<f->size) {
  ssize_t n=write(fd,(char*)f->bytes+pos,f->size-pos);
  if(n<0&&errno==EINTR)continue;
  if(n<=0){ok=0;break;}pos+=(size_t)n;
 }
 if(fd>=0){if(ok&&fsync(fd))ok=0;if(close(fd))ok=0;}
 if(ok&&rename(part,done))ok=0;
 if(ok) {
  logline("RAW_READY frame=%llu width=%u height=%u format=NV12 bytes=%zu file=%s",(unsigned long long)f->frame,f->w,f->h,f->size,done);
  free(f->bytes);f->bytes=NULL;
  int rc=early_encode(f);
  logline("ENCODE_EARLY_END token=%llu rc=%d",(unsigned long long)f->token,rc);
  if(rc)a5_disarm();
 }
 else {logline("RAW_SKIP writer errno=%d bytes=%zu",errno,pos);if(fd>=0)unlink(part);a5_disarm();}
 free(f->bytes);free(f);return NULL;
}
static int publish_job(A5Job *job) {
 char tmp[256];snprintf(tmp,sizeof(tmp),A5_RUN "/job-%llu.part",(unsigned long long)job->token);
 int fd=open(tmp,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd<0)return 1;
 int rc=write(fd,job,sizeof(*job))!=sizeof(*job)||fsync(fd);close(fd);
 if(!rc)rc=link(tmp,A5_JOB);unlink(tmp);return rc;
}
static A5PhotoLutFormat observed_format(uint32_t width,uint32_t height) {
 /* The JPEG node sees the factory L/M main buffers.  L 16:9 is 8000x4512;
  * its central 2x is 4000x2256, the same size as factory M 16:9, so the
  * format must be selected from the observed input before any crop. */
 if(width==7296&&height==5472)return A5_PHOTO_LUT_L43;
 if(width==8000&&height==4512)return A5_PHOTO_LUT_L169;
 if(width==3648&&height==2736)return A5_PHOTO_LUT_M43;
 if(width==4000&&height==2256)return A5_PHOTO_LUT_M169;
 return A5_PHOTO_LUT_UNSUPPORTED;
}
static void copy_native_once(uintptr_t image,const uint32_t fmt[32],uint64_t frame,uint32_t sequence) {
 /* Accept only the observed main capture buffers, never companion streams
  * or sequence 0 (dependencies not satisfied). */
 A5PhotoLutFormat observed=observed_format(fmt[0],fmt[1]);
 if(observed==A5_PHOTO_LUT_UNSUPPORTED||sequence!=1||fmt[3]!=3||access(FLAG,F_OK))return;
 A5PhotoLutFormat format=a5_photo_lut_format();
 if(format==A5_PHOTO_LUT_UNSUPPORTED)format=observed;
 if(format!=observed)return;
 A5PhotoGeometry input=a5_photo_lut_geometry(format);
 if(fmt[0]!=input.window.width||fmt[1]!=input.window.height)return;
 A5Job job={.magic=A5_JOB_MAGIC,.version=2,.token=a5_clock_ns(),.frame=frame,.zoom=a5_zoom(),.lut_matrix=601,.lut_limited=0};
 A5PhotoCrop aspect=format==A5_PHOTO_LUT_L43?a5_photo_aspect():A5_PHOTO_FULL;
 if(format!=A5_PHOTO_LUT_L43&&format!=A5_PHOTO_LUT_L169)job.zoom=1;
 int format_confirmed;
 A5LutSetting lut=lut_snapshot(job.token,format,&format_confirmed);
 if(!format_confirmed) {
  if(format==A5_PHOTO_LUT_L43){aspect=A5_PHOTO_FULL;job.zoom=1;lut.id=0;}
  else if(format==A5_PHOTO_LUT_L169)lut.id=0;
  else return;
 }
 if(aspect==A5_PHOTO_SQUARE||aspect==A5_PHOTO_SCOPE) {
  job.zoom=1;
  job.reserved|=aspect==A5_PHOTO_SQUARE?A5_JOB_SQUARE:A5_JOB_SCOPE;
 }
 job.lut_id=lut.id;job.lut_strength=lut.strength;
 if(job.zoom==2)job.reserved|=A5_JOB_ROI;
 if(job.lut_id)job.reserved|=A5_JOB_LUT;
 if(format!=A5_PHOTO_LUT_L43)job.reserved|=(uint32_t)format<<A5_JOB_FORMAT_SHIFT;
 A5PhotoCrop crop=a5_job_crop(&job);
 A5PhotoGeometry geometry=a5_job_geometry(&job);
 if(crop==A5_PHOTO_FULL&&!job.lut_id)return;
 if(crop!=A5_PHOTO_FULL||job.lut_id)job.reserved|=A5_JOB_EARLY;
 if((format==A5_PHOTO_LUT_M43||format==A5_PHOTO_LUT_M169)&&
    (!job.lut_id||a5_photo_lut_format()!=format))return;
 snprintf(job.raw,sizeof(job.raw),A5_RUN "/%llu.nv12",(unsigned long long)job.token);
 if(publish_job(&job)){logline("JOB_COLLISION_OR_IO frame=%llu; disarm instead of cross-pairing",(unsigned long long)frame);a5_disarm();return;}
 logline("JOB_BEGIN token=%llu frame=%llu format=%u zoom=%u lut=%u strength=%u matrix=601 range=full crop=%u",(unsigned long long)job.token,(unsigned long long)frame,(unsigned)format,job.zoom,job.lut_id,job.lut_strength,(unsigned)crop);
 if(!(job.reserved&A5_JOB_EARLY))return;
 uint32_t state[3]={0};uintptr_t cpu=0;uint64_t lengths[2]={0},offsets[2]={0};
 int metadata=readmem((void*)(image+0x10),state,sizeof(state))&&
    readmem((void*)(image+0x20),&cpu,8)&&readmem((void*)(image+0x48),lengths,16)&&readmem((void*)(image+0x68),offsets,16);
 uint64_t sizes[2];memcpy(&sizes[0],(char*)fmt+0x38,8);memcpy(&sizes[1],(char*)fmt+0x60,8);
 logline("RAW_META readable=%d bound=%u batch=%u handle_present=%d cpu_present=%d Y=%u/%u/%u/%u/%llu native_bytes=%llu UV=%u/%u/%u/%u/%llu native_bytes=%llu offsets=%llu/%llu",
  metadata,state[0],state[1],state[2]!=0,cpu!=0,fmt[6],fmt[7],fmt[8],fmt[9],(unsigned long long)sizes[0],(unsigned long long)lengths[0],
  fmt[16],fmt[17],fmt[18],fmt[19],(unsigned long long)sizes[1],(unsigned long long)lengths[1],(unsigned long long)offsets[0],(unsigned long long)offsets[1]);
 if(!metadata||state[0]!=1||state[1]!=1||!state[2]||!cpu) {
  logline("RAW_SKIP unbound/batched/unmapped input");a5_disarm();return;
 }
 if(fmt[6]!=fmt[0]||fmt[7]!=fmt[1]||fmt[16]!=fmt[0]||fmt[17]!=fmt[1]/2||
    sizes[0]!=lengths[0]||sizes[1]!=lengths[1]||cpu>UINTPTR_MAX-offsets[0]||cpu>UINTPTR_MAX-offsets[1]) {
  logline("RAW_SKIP unsupported plane layout");a5_disarm();return;
 }
 A5Plane planes[2]={{cpu+offsets[0],lengths[0],fmt[8],fmt[9]},
                    {cpu+offsets[1],lengths[1],fmt[18],fmt[19]}};
 logline("RAW_LAYOUT frame=%llu Y=%u/%u/%llu UV=%u/%u/%llu offsets=%llu/%llu",
  (unsigned long long)frame,planes[0].stride,planes[0].scanlines,(unsigned long long)lengths[0],
  planes[1].stride,planes[1].scanlines,(unsigned long long)lengths[1],
  (unsigned long long)offsets[0],(unsigned long long)offsets[1]);
 /* Same-version CSLBufferCacheOpHW log explicitly names Inv then Clean.
  * Only invalidate for CPU reads; never clean or modify a source pixel. */
 int cache=cache_op?cache_op((int)state[2],1,0):-1;
 if(cache){logline("RAW_SKIP CPU cache invalidate rc=%d",cache);a5_disarm();return;}
 OwnedFrame *owned=calloc(1,sizeof(*owned));if(!owned){logline("RAW_SKIP allocation");a5_disarm();return;}
 owned->w=geometry.window.width;owned->h=geometry.window.height;
 owned->frame=frame;owned->token=job.token;owned->lut_id=job.lut_id;owned->lut_strength=job.lut_strength;
 owned->crop=crop;owned->geometry=geometry;owned->size=a5_photo_nv12_bytes(geometry);
 snprintf(owned->path,sizeof(owned->path),"%s",job.raw);
 logline("RAW_COPY_METHOD %s kernel-pipe; original source untouched",crop==A5_PHOTO_FULL?"full-L":"center-ROI");
 owned->bytes=malloc(owned->size);
 int result=owned->bytes?a5_nv12_copy_window_pipe(fmt[0],fmt[1],planes,geometry.window,owned->bytes,owned->size):8;
 if(!result&&job.zoom==2&&access(A5_RUN "/verify-roi-once",F_OK)==0) {
  unlink(A5_RUN "/verify-roi-once");size_t full_size=(size_t)fmt[0]*fmt[1]*3/2;
  void *full=malloc(full_size),*legacy=malloc(owned->size);
  int check=!full||!legacy?8:a5_nv12_copy_pipe(fmt[0],fmt[1],planes,full,full_size);
  if(!check)check=a5_nv12_center_2x(full,full_size,fmt[0],fmt[1],legacy,owned->size);
  if(!check&&memcmp(legacy,owned->bytes,owned->size))check=9;
  logline("ROI_SAME_FRAME_COMPARE token=%llu bytes=%zu rc=%d",(unsigned long long)job.token,owned->size,check);
  free(full);free(legacy);if(check)result=check;
 }
 if(result){logline("RAW_SKIP copy rc=%d errno=%d; original buffer untouched",result,errno);free(owned->bytes);free(owned);a5_disarm();return;}
 pthread_t thread;
 if(pthread_create(&thread,NULL,write_owned,owned)){logline("RAW_SKIP writer thread");free(owned->bytes);free(owned);a5_disarm();return;}
 pthread_detach(thread);
}
static void request_info(void *data) {
 uintptr_t req[2]={0},capture=0;uint64_t frame=0;uint32_t sequence=0;
 if(!readmem(data,req,sizeof(req)))return;
 if(readmem((void*)req[0],&capture,8))readmem((void*)(capture+8),&frame,8);
 readmem((void*)(req[0]+0x10120),&sequence,4);
 uint32_t counts[2]={0};uintptr_t ports=0;
 if(!readmem((void*)req[1],counts,8)||!readmem((void*)(req[1]+0x10),&ports,8))return;
 logline("REQUEST frame=%llu sequence=%u input_count=%u",(unsigned long long)frame,sequence,counts[1]);
 if(counts[1]>8)return;
 for(unsigned i=0;i<counts[1];i++) {
  uintptr_t port[2]={0};uint32_t fmt[32]={0},ready=0;
  if(!readmem((void*)(ports+i*0x48),port,16)||!port[1])continue;
  if(!readmem((void*)(port[1]+0xa8),fmt,sizeof(fmt)))continue;
  readmem((void*)(port[1]+0x228),&ready,4);
  logline("INPUT frame=%llu port=%u ready=%u imageformat_u32=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u",
   (unsigned long long)frame,(unsigned)port[0],ready,
   fmt[0],fmt[1],fmt[2],fmt[3],fmt[4],fmt[5],fmt[6],fmt[7],fmt[8],fmt[9],fmt[10],fmt[11],fmt[12],fmt[13],fmt[14],fmt[15]);
  if(ready==1&&(uint32_t)port[0]==0)copy_native_once(port[1],fmt,frame,sequence);
 }
}
static int init0(void *self,void *in,void *out) {
 int r=((int(*)(void*,void*,void*))original[0])(self,in,out);logline("INIT slot=98 rc=%d",r);return r;
}
static int init1(void *self,void *in,void *out) {
 int r=((int(*)(void*,void*,void*))original[1])(self,in,out);logline("INIT slot=120 rc=%d",r);return r;
}
static int exec0(void *self,void *data) {
 if(access(FLAG,F_OK)==0)request_info(data);
 return ((int(*)(void*,void*))original[2])(self,data);
}
static int exec1(void *self,void *data) {
 if(access(FLAG,F_OK)==0)request_info(data);
 return ((int(*)(void*,void*))original[3])(self,data);
}
static void *replacement[4]={(void*)init0,(void*)init1,(void*)exec0,(void*)exec1};
static int patch_table(void *table) {
 for(unsigned i=0;i<4;i++) {
  void *value=NULL;if(!readmem((char*)table+slots[i],&value,8)||value!=original[i])return 2;
 }
 long ps=sysconf(_SC_PAGESIZE);uintptr_t start=(uintptr_t)table&~((uintptr_t)ps-1);
 size_t size=(((uintptr_t)table+680+(uintptr_t)ps-1)&~((uintptr_t)ps-1))-start;
 if(mprotect((void*)start,size,PROT_READ|PROT_WRITE))return 3;
 for(unsigned i=0;i<4;i++)__atomic_store_n((void**)((char*)table+slots[i]),replacement[i],__ATOMIC_RELEASE);
 if(mprotect((void*)start,size,PROT_READ))return 4;
 return 0;
}
static void install(void *handle) {
 pthread_mutex_lock(&lock);
 if(!patched) {
  void *table=dlsym(handle,"_ZTVN4CamX11JPEGEncNodeE");
  for(unsigned i=0;i<4;i++)original[i]=dlsym(handle,symbols[i]);
  cache_op=dlsym(handle,"CSLBufferCacheOp");
  int valid=table!=NULL;for(unsigned i=0;i<4;i++)if(!original[i])valid=0;
  int result=valid?patch_table(table):1;
  logline("PATCH verified-vtable-slots result=%d",result);
  if(result==0)patched=1;else unlink(FLAG);
 }
 pthread_mutex_unlock(&lock);
}
void *dlopen(const char *file,int flags) {
 void *(*real)(const char*,int)=dlsym(RTLD_NEXT,"dlopen");
 void *h=real(file,flags);
 if(a5_photo_feature(A5_FEATURE_JPEG)&&!entering&&h&&file&&strstr(file,"camera.qcom.so")&&access(FLAG,F_OK)==0) {
  entering=1;install(h);entering=0;
 }
 return h;
}

/* Same ARM code path and read-only page transition, using only fake metadata. */
static int fake_init(void *a,void *b,void *c){(void)a;(void)b;(void)c;return 17;}
static int fake_exec(void *a,void *b){(void)a;(void)b;return 23;}
int a5_native_jpeg_selftest(void) {
 size_t ps=sysconf(_SC_PAGESIZE);
 void *table=mmap(NULL,ps,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);if(table==MAP_FAILED)return 10;
 original[0]=original[1]=(void*)fake_init;original[2]=original[3]=(void*)fake_exec;
 for(unsigned i=0;i<4;i++)memcpy((char*)table+slots[i],&original[i],8);
 if(mprotect(table,ps,PROT_READ)){munmap(table,ps);return 11;}
 int r=patch_table(table);
 if(!r)for(unsigned i=0;i<4;i++) {
  void *fn=*(void**)((char*)table+slots[i]);
  int result=i<2?((int(*)(void*,void*,void*))fn)(NULL,NULL,NULL):((int(*)(void*,void*))fn)(NULL,NULL);
  if(result!=(i<2?17:23))r=12;
 }
 munmap(table,ps);return r;
}
