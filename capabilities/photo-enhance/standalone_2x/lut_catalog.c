#define _GNU_SOURCE
#include "lut_catalog.h"
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <time.h>
#include <errno.h>
#ifndef A5_HOME
#define A5_HOME "/data/local/a5-2x"
#endif
#ifndef A5_RUN
#define A5_RUN "/run/a5-2x"
#endif
#ifndef A5_CACHE
#define A5_CACHE "/mnt/media_rw/emulated/A5Enhance/.a5-luts/cache/"
#endif
typedef struct {char magic[4];uint32_t version,count,reserved;uint64_t generation;} Header;
_Static_assert(sizeof(Header)==24,"catalog header ABI");
_Static_assert(sizeof(A5CatalogEntry)==392,"catalog entry ABI");
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static A5CatalogSnapshot cached;
static struct stat last_stat;
static int initialized,have_stat;
typedef struct {A5CatalogSnapshot snapshot;struct stat stat;int valid,have_stat;} VideoView;
static VideoView video_views[3];

/* Reject overlong encodings, surrogates and controls; strings always end in NUL. */
static int text_ok(const char *s,size_t cap) {
 const unsigned char *p=(const unsigned char*)s,*end=memchr(s,0,cap);
 if(!end||end==p)return 0;
 while(p<end){uint32_t cp=*p++;unsigned more=0;
  if(cp<0x80){if(cp<32||cp==127)return 0;continue;}
  if(cp>=0xc2&&cp<=0xdf){cp&=31;more=1;}
  else if(cp>=0xe0&&cp<=0xef){cp&=15;more=2;}
  else if(cp>=0xf0&&cp<=0xf4){cp&=7;more=3;}else return 0;
  unsigned n=more;while(more--){if(p>=end||(*p&0xc0)!=0x80)return 0;cp=(cp<<6)|(*p++&63);}
  if((n==1&&cp<0x80)||(n==2&&cp<0x800)||(n==3&&cp<0x10000)||cp>0x10ffff||(cp>=0xd800&&cp<=0xdfff))return 0;
 }
 for(const unsigned char *q=end+1;q<(const unsigned char*)s+cap;q++)if(*q)return 0;
 return 1;
}
static int hexchar(char c){return(c>='0'&&c<='9')||(c>='a'&&c<='f');}
static int path_ok(const A5CatalogEntry *e) {
 if(!text_ok(e->path,sizeof(e->path)))return 0;
 const char *names[]={"lan","mei","ju","zhu"};char path[256];
 if(e->flags&A5_CATALOG_BUILTIN){
  if(e->id<1||e->id>4)return 0;
  snprintf(path,sizeof(path),A5_HOME "/photo-luts/%s.a5lt",names[e->id-1]);return !strcmp(e->path,path);
 }
 if(e->id<5||strncmp(e->path,A5_CACHE,strlen(A5_CACHE)))return 0;
 const char *tail=e->path+strlen(A5_CACHE);
 if(strlen(tail)!=69||strcmp(tail+64,".a5lt"))return 0;
 static const char digits[]="0123456789abcdef";
 for(unsigned n=0;n<64;n++)if(!hexchar(tail[n])||tail[n]!=digits[(e->sha256[n/2]>>(n%2?0:4))&15])return 0;
 return 1;
}
static int same_stat(const struct stat *a,const struct stat *b){
 return a->st_dev==b->st_dev&&a->st_ino==b->st_ino&&a->st_size==b->st_size&&a->st_mtime==b->st_mtime&&a->st_ctime==b->st_ctime
#ifdef __APPLE__
 &&a->st_mtimespec.tv_nsec==b->st_mtimespec.tv_nsec&&a->st_ctimespec.tv_nsec==b->st_ctimespec.tv_nsec
#else
 &&a->st_mtim.tv_nsec==b->st_mtim.tv_nsec&&a->st_ctim.tv_nsec==b->st_ctim.tv_nsec
#endif
 ;
}
static int read_all(int fd,void *buf,size_t size){
 char *p=buf;while(size){ssize_t n=read(fd,p,size);if(n<=0)return 0;p+=n;size-=(size_t)n;}return 1;
}
static void seed(void){
 memset(&cached,0,sizeof(cached));
 initialized=1;
}
static void refresh(void){
 struct stat st,after;Header h;int fd=open(A5_HOME "/lut-catalog.bin",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
 if(fd<0){if(!initialized&&errno==ENOENT)seed();return;}
 if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<24||st.st_size>24+(off_t)392*A5_CATALOG_MAX)goto done;
 if(have_stat&&same_stat(&st,&last_stat))goto done;
 if(!read_all(fd,&h,sizeof(h))||memcmp(h.magic,"A5LC",4)||h.version!=1||h.reserved||h.count>A5_CATALOG_MAX||st.st_size!=24+(off_t)h.count*392)goto done;
 A5CatalogSnapshot *next=calloc(1,sizeof(*next));if(!next)goto done;
 next->generation=h.generation;next->count=h.count;
 if(!read_all(fd,next->entries,h.count*392)||fstat(fd,&after)||!same_stat(&st,&after))goto invalid;
 uint32_t previous=0;unsigned builtins=0,visible=0;
 for(unsigned i=0;i<h.count;i++){A5CatalogEntry *e=&next->entries[i];
  if(!e->id||e->id<=previous||(e->flags&~3U)||!text_ok(e->name,96)||!path_ok(e))goto invalid;
  previous=e->id;if(e->flags&1)visible++;
  if(e->flags&2){if(e->flags!=3)goto invalid;builtins|=1U<<(e->id-1);}
 }
 if((builtins!=0&&builtins!=15)||visible>100||(initialized&&cached.generation>h.generation))goto invalid;
 memcpy(&cached,next,sizeof(cached));last_stat=st;have_stat=initialized=1;
invalid:free(next);
done:close(fd);
}
int a5_catalog_snapshot(A5CatalogSnapshot *out){if(!out)return -1;pthread_mutex_lock(&lock);refresh();int ok=initialized;if(ok)memcpy(out,&cached,sizeof(*out));pthread_mutex_unlock(&lock);return ok?0:-1;}
int a5_catalog_lookup(uint32_t id,A5CatalogEntry *out){int found=0;pthread_mutex_lock(&lock);refresh();for(unsigned i=0;i<cached.count;i++)if(cached.entries[i].id==id){if(out)*out=cached.entries[i];found=1;break;}pthread_mutex_unlock(&lock);return found;}
int a5_catalog_is_visible(uint32_t id){A5CatalogEntry e;return a5_catalog_lookup(id,&e)&&(e.flags&1);}
uint32_t a5_catalog_first_visible(void){uint32_t id=0;pthread_mutex_lock(&lock);refresh();for(unsigned i=0;i<cached.count;i++)if(cached.entries[i].flags&1){id=cached.entries[i].id;break;}pthread_mutex_unlock(&lock);return id;}
uint64_t a5_catalog_generation(void){pthread_mutex_lock(&lock);refresh();uint64_t generation=cached.generation;pthread_mutex_unlock(&lock);return generation;}
/* Video views share immutable asset identities, never the photo visibility
 * cache. Unlike the photo fallback, missing video metadata cannot seed looks. */
static int refresh_video(unsigned profile) {
 if(profile<1||profile>3)return 0;
 VideoView *view=&video_views[profile-1];
 const char *leaves[]={"video-standard-catalog.bin","video-dlogm-catalog.bin","video-hlg-catalog.bin"};
 char path[256];snprintf(path,sizeof(path),A5_HOME "/%s",leaves[profile-1]);
 int fd=open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);struct stat st,after;Header h;int ok=0;
 if(fd<0){view->valid=0;return 0;}
 if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<24||st.st_size>24+(off_t)392*A5_CATALOG_MAX)goto done_video;
 if(view->valid&&view->have_stat&&same_stat(&st,&view->stat)){ok=1;goto done_video;}
 if(!read_all(fd,&h,sizeof(h))||memcmp(h.magic,"A5LC",4)||h.version!=1||h.reserved||h.count>A5_CATALOG_MAX||st.st_size!=24+(off_t)392*h.count)goto done_video;
 A5CatalogSnapshot *next=calloc(1,sizeof(*next));if(!next)goto done_video;
 next->count=h.count;next->generation=h.generation;
 if(!read_all(fd,next->entries,h.count*392)||fstat(fd,&after)||!same_stat(&st,&after))goto invalid_video;
 uint32_t previous=0;unsigned builtins=0,visible=0;
 for(unsigned i=0;i<h.count;i++){
  A5CatalogEntry *e=&next->entries[i];
  if(!e->id||e->id<=previous||(e->flags&~3U)||!text_ok(e->name,96)||!path_ok(e))goto invalid_video;
  previous=e->id;if(e->flags&1)visible++;
  if(e->flags&2)builtins|=1U<<(e->id-1);
 }
 if((builtins!=0&&builtins!=15)||visible>100||(view->have_stat&&view->snapshot.generation>h.generation))goto invalid_video;
 memcpy(&view->snapshot,next,sizeof(*next));view->stat=st;view->have_stat=1;ok=1;
invalid_video:free(next);
done_video:close(fd);view->valid=ok;return ok;
}
int a5_catalog_video_snapshot(unsigned profile,A5CatalogSnapshot *out){if(!out)return -1;pthread_mutex_lock(&lock);int ok=refresh_video(profile);if(ok)memcpy(out,&video_views[profile-1].snapshot,sizeof(*out));pthread_mutex_unlock(&lock);return ok?0:-1;}
int a5_catalog_video_lookup(unsigned profile,uint32_t id,A5CatalogEntry *out){int found=0;pthread_mutex_lock(&lock);if(refresh_video(profile)){A5CatalogSnapshot *s=&video_views[profile-1].snapshot;for(unsigned i=0;i<s->count;i++)if(s->entries[i].id==id){if(out)*out=s->entries[i];found=1;break;}}pthread_mutex_unlock(&lock);return found;}
int a5_catalog_video_is_visible(unsigned profile,uint32_t id){A5CatalogEntry e;return a5_catalog_video_lookup(profile,id,&e)&&(e.flags&1);}
uint32_t a5_catalog_video_first_visible(unsigned profile){uint32_t id=0;pthread_mutex_lock(&lock);if(refresh_video(profile)){A5CatalogSnapshot *s=&video_views[profile-1].snapshot;for(unsigned i=0;i<s->count;i++)if(s->entries[i].flags&1){id=s->entries[i].id;break;}}pthread_mutex_unlock(&lock);return id;}
int a5_catalog_request_scan(uint64_t *token){
 struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;
 uint64_t value=(uint64_t)t.tv_sec*1000000000ULL+t.tv_nsec;char temp[256],text[80];
 int lf=open(A5_RUN "/lut-scan.lock",O_RDWR|O_CREAT|O_NOFOLLOW|O_CLOEXEC,0600);if(lf<0)return 0;
 if(flock(lf,LOCK_EX)){close(lf);return 0;}
 FILE *prior=fopen(A5_RUN "/lut-scan.request","r");unsigned long long old=0;if(prior){if(fscanf(prior,"%llu",&old)==1&&value<=old)value=old+1;fclose(prior);}
 snprintf(temp,sizeof(temp),A5_RUN "/lut-scan.%ld.part",(long)getpid());int fd=open(temp,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);int ok=0;
 if(fd>=0){int n=snprintf(text,sizeof(text),"%llu\n",(unsigned long long)value);ok=write(fd,text,(size_t)n)==n&&!fsync(fd);if(close(fd))ok=0;if(ok&&rename(temp,A5_RUN "/lut-scan.request"))ok=0;if(!ok)unlink(temp);}
 flock(lf,LOCK_UN);close(lf);if(ok&&token)*token=value;return ok;
}
int a5_catalog_scan_complete(uint64_t token,uint32_t *count,uint32_t *invalid){
 char text[160]={0},extra;int fd=open(A5_RUN "/lut-scan.complete",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return 0;ssize_t n=read(fd,text,sizeof(text)-1);close(fd);
 unsigned long long done=0,generation=0;unsigned c=0,bad=0;
 if(n<=0||sscanf(text,"%llu %llu %u %u %c",&done,&generation,&c,&bad,&extra)!=4||done<token||c>100)return 0;
 if(count)*count=c;if(invalid)*invalid=bad;return 1;
}
