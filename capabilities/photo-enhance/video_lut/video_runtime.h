#ifndef A5_VIDEO_LUT_RUNTIME_H
#define A5_VIDEO_LUT_RUNTIME_H
#include "../standalone_2x/runtime.h"
#include "../standalone_2x/lut_catalog.h"
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdio.h>
#include <string.h>

#define A5_VIDEO_SETTING A5_HOME "/video-lut.setting"
#define A5_VIDEO_LAST A5_HOME "/video-lut.last-style"
#define A5_VIDEO_ERROR A5_RUN "/video-lut.error"
enum {A5_VIDEO_PROFILE_UNKNOWN=0,A5_VIDEO_PROFILE_STANDARD=1,A5_VIDEO_PROFILE_DLOGM=2,A5_VIDEO_PROFILE_HLG=3};
typedef struct {unsigned mode,profile,supported,recording;} A5VideoContext;
/* The guard publishes four bounded integers atomically. Only a tested backend
 * can publish supported=1. This header alone never enables video processing. */
static inline A5VideoContext a5_video_context(void) {
 A5VideoContext c={0};char text[96]={0},extra;unsigned m,p,s,r;
 int fd=open(A5_RUN "/video-lut.context",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return c;
 ssize_t n=read(fd,text,sizeof(text)-1);close(fd);
 if(n>0&&sscanf(text,"%u %u %u %u %c",&m,&p,&s,&r,&extra)==4&&m<=255&&p<=3&&s<=1&&r<=1)c=(A5VideoContext){m,p,s,r};
 return c;
}
static inline int a5_video_mode(void){return a5_video_context().mode==1;}
static inline unsigned a5_video_profile(void){return a5_video_context().profile;}
static inline int a5_video_supported(void){A5VideoContext c=a5_video_context();return c.mode==1&&c.profile==1&&c.supported;}
static inline int a5_video_recording(void){return a5_video_context().recording!=0;}
static inline A5LutSetting a5_video_selected(void) {
 A5LutSetting s={0,60};char text[64]={0},extra;unsigned id,pct;
 int fd=open(A5_VIDEO_SETTING,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return s;
 ssize_t n=read(fd,text,sizeof(text)-1);close(fd);
 if(n>0&&sscanf(text,"%u %u %c",&id,&pct,&extra)==2&&pct>=20&&pct<=100&&pct%20==0)s=(A5LutSetting){id,pct};
 return s;
}
static inline A5LutSetting a5_video_active(void) {
 A5LutSetting s={0,60};char text[64]={0},extra;unsigned id,pct;
 int fd=open(A5_RUN "/video-lut.active",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return s;
 ssize_t n=read(fd,text,sizeof(text)-1);close(fd);
 if(n>0&&sscanf(text,"%u %u %c",&id,&pct,&extra)==2&&pct<=100)s=(A5LutSetting){id,pct};
 return s;
}
static inline unsigned a5_video_last_style(void) {
 unsigned id=0;FILE *f=fopen(A5_VIDEO_LAST,"r");if(f){if(fscanf(f,"%u",&id)!=1)id=0;fclose(f);}
 unsigned p=a5_video_profile();return a5_catalog_video_is_visible(p,id)?id:a5_catalog_video_first_visible(p);
}
static inline int a5_video_atomic_text(const char *path,const char *text) {
 char part[256];snprintf(part,sizeof(part),"%s.%ld.video-part",path,(long)getpid());
 int fd=open(part,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);if(fd<0)return 0;
 size_t n=strlen(text);int ok=write(fd,text,n)==(ssize_t)n&&!fsync(fd);if(close(fd))ok=0;
 if(ok&&rename(part,path))ok=0;if(!ok)unlink(part);return ok;
}
static inline int a5_video_write(unsigned id,unsigned pct) {
 A5VideoContext c=a5_video_context();if(c.mode!=1||c.profile!=1||!c.supported||c.recording||pct<20||pct>100||pct%20||
    (id&&!a5_catalog_video_is_visible(c.profile,id)))return 0;
 int fd=open(A5_RUN "/video-lut-setting.lock",O_RDWR|O_CREAT|O_NOFOLLOW|O_CLOEXEC,0600);if(fd<0)return 0;
 if(flock(fd,LOCK_EX)){close(fd);return 0;}
 char text[64];snprintf(text,sizeof(text),"%u %u\n",id,pct);int ok=a5_video_atomic_text(A5_VIDEO_SETTING,text);
 if(ok&&id){snprintf(text,sizeof(text),"%u\n",id);ok=a5_video_atomic_text(A5_VIDEO_LAST,text);}
 flock(fd,LOCK_UN);close(fd);return ok;
}
#endif
