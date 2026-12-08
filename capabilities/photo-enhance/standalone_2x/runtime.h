#ifndef A5_2X_RUNTIME_H
#define A5_2X_RUNTIME_H
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <time.h>
#include <sys/stat.h>
#include "lut_catalog.h"
#include "photo_features.h"
#include "photo_geometry.h"

#ifndef A5_RUN
#define A5_RUN "/run/a5-2x"
#endif
#ifndef A5_HOME
#define A5_HOME "/data/local/a5-2x"
#endif
#define A5_ACTIVE A5_RUN "/enabled"
#define A5_ZOOM A5_RUN "/zoom"
#define A5_LOG A5_RUN "/runtime.log"
#define A5_JOB A5_RUN "/pending.job"
#define A5_JOB_MAGIC 0x41353258U
#define A5_JOB_ROI 1U
#define A5_JOB_EARLY 2U
#define A5_JOB_LUT 4U
#define A5_JOB_SQUARE 8U
#define A5_JOB_SCOPE 16U
#define A5_JOB_ASPECT (A5_JOB_SQUARE | A5_JOB_SCOPE)
#define A5_JOB_FORMAT_SHIFT 5U
#define A5_JOB_FORMAT_MASK (7U << A5_JOB_FORMAT_SHIFT)
#define A5_PHOTO_ASPECT A5_RUN "/photo-aspect"
#define A5_LUT_SETTING A5_HOME "/photo-lut.setting"
#define A5_LUT_ERROR A5_RUN "/photo-lut.error"
typedef struct { uint32_t id,strength; } A5LutSetting;
typedef struct {
    uint32_t magic,version;
    uint64_t token,frame;
    uint32_t zoom,reserved;
    uint32_t lut_id,lut_strength,lut_matrix,lut_limited;
    char raw[192];
} A5Job;
static inline uint64_t a5_clock_ns(void) {
    struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000ULL+t.tv_nsec;
}
static inline int a5_eligible(void) {
    char c=0;int fd=open(A5_RUN "/eligible",O_RDONLY|O_NOFOLLOW);
    if(fd>=0){if(read(fd,&c,1)!=1)c=0;close(fd);}
    return access(A5_ACTIVE,F_OK)==0&&c=='1';
}
/* 1:1/2.39:1 choices may select factory L (4:3) from another factory size.
 * The active crop still requires the full L single-shot eligibility.  L 16:9
 * 2x uses the same eligible gate but a distinct source geometry. */
static inline char a5_photo_crop_status(void) {
    if(!a5_photo_feature(A5_FEATURE_CROP))return 0;
    char status=0;
    int fd=open(A5_RUN "/photo-crop.supported",O_RDONLY|O_NOFOLLOW|O_NONBLOCK);
    if(fd>=0){(void)read(fd,&status,1);close(fd);}
    return status;
}
static inline int a5_photo_crop_ready(void) {
    return a5_photo_crop_status()=='2'&&a5_eligible();
}
static inline A5PhotoCrop a5_photo_aspect(void) {
    if(!a5_photo_crop_ready()||access(A5_RUN "/metadata-enabled",F_OK)!=0)return A5_PHOTO_FULL;
    char value[3]={0};
    int fd=open(A5_PHOTO_ASPECT,O_RDONLY|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0)return A5_PHOTO_FULL;
    ssize_t length=read(fd,value,sizeof(value));
    close(fd);
    if(length!=2||value[1]!='\n')return A5_PHOTO_FULL;
    if(value[0]=='s')return A5_PHOTO_SQUARE;
    if(value[0]=='w')return A5_PHOTO_SCOPE;
    return A5_PHOTO_FULL;
}
static inline A5PhotoLutFormat a5_job_input_format(const A5Job *job) {
    unsigned code=(job->reserved&A5_JOB_FORMAT_MASK)>>A5_JOB_FORMAT_SHIFT;
    return code?(A5PhotoLutFormat)code:A5_PHOTO_LUT_L43;
}
static inline A5PhotoCrop a5_job_crop(const A5Job *job) {
    if(job->reserved&A5_JOB_SQUARE)return A5_PHOTO_SQUARE;
    if(job->reserved&A5_JOB_SCOPE)return A5_PHOTO_SCOPE;
    if(job->zoom==2)
        return a5_job_input_format(job)==A5_PHOTO_LUT_L169?
            A5_PHOTO_L169_2X:A5_PHOTO_2X;
    return A5_PHOTO_FULL;
}
static inline A5PhotoGeometry a5_photo_input_geometry(A5PhotoLutFormat format) {
    return a5_photo_lut_geometry(format);
}
static inline A5PhotoGeometry a5_job_geometry(const A5Job *job) {
    A5PhotoLutFormat format=a5_job_input_format(job);
    if(format==A5_PHOTO_LUT_L43)return a5_photo_geometry(a5_job_crop(job));
    if(format==A5_PHOTO_LUT_L169&&a5_job_crop(job)==A5_PHOTO_L169_2X)
        return a5_photo_geometry(A5_PHOTO_L169_2X);
    return a5_photo_lut_geometry(format);
}
static inline int a5_zoom(void) {
    if(!a5_photo_feature(A5_FEATURE_ZOOM)||!a5_eligible())return 1;
    char c=0;int fd=open(A5_ZOOM,O_RDONLY|O_NOFOLLOW);
    if(fd>=0){if(read(fd,&c,1)!=1)c=0;close(fd);}
    return c=='2'?2:1;
}
static inline int a5_photo_detail_daily(void) {
    return access(A5_HOME "/preview-detail.enabled",F_OK)==0;
}
static inline int a5_photo_detail_enabled(void) {
    if(!a5_photo_feature(A5_FEATURE_PHOTO_VIEW))return 0;
    const char *trial=getenv("A5_PHOTO_PREVIEW_DETAIL");
    return (trial&&!strcmp(trial,"1"))||a5_photo_detail_daily();
}
static inline A5LutSetting a5_lut_read(const char *path) {
    A5LutSetting s={0,60};char text[64]={0},extra=0;
    int fd=open(path,O_RDONLY|O_NOFOLLOW);if(fd<0)return s;
    struct stat st;ssize_t n=-1;
    if(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_size>0&&st.st_size<(off_t)sizeof(text))n=read(fd,text,sizeof(text)-1);
    close(fd);unsigned id=0,strength=0;
    if(n>0&&sscanf(text,"%u %u %c",&id,&strength,&extra)==2&&(!id||a5_catalog_lookup(id,NULL))&&strength<=100&&strength%10==0){s.id=id;s.strength=strength;}
    return s;
}
static inline A5LutSetting a5_lut_selected(void){return a5_lut_read(A5_LUT_SETTING);}
static inline unsigned a5_lut_last_style(void) {
    A5LutSetting selected=a5_lut_selected();if(selected.id&&a5_catalog_is_visible(selected.id))return selected.id;
    char text[24]={0},extra=0;unsigned id=1;int fd=open(A5_HOME "/photo-lut.last-style",O_RDONLY|O_NOFOLLOW);
    if(fd>=0){ssize_t n=read(fd,text,sizeof(text)-1);close(fd);if(n<=0||sscanf(text,"%u %c",&id,&extra)!=1||!a5_catalog_is_visible(id))id=a5_catalog_first_visible();}
    return id;
}
static inline int a5_lut_remember(unsigned id) {
    if(!id||!a5_catalog_lookup(id,NULL))return 0;
    char part[256],text[24];snprintf(part,sizeof(part),A5_HOME "/photo-lut.last-style.%ld.part",(long)getpid());
    int n=snprintf(text,sizeof(text),"%u\n",id);
    int fd=open(part,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd<0)return 0;
    int ok=write(fd,text,(size_t)n)==n;if(ok&&fsync(fd))ok=0;if(close(fd))ok=0;
    if(ok&&rename(part,A5_HOME "/photo-lut.last-style"))ok=0;if(!ok)unlink(part);return ok;
}
static inline A5PhotoLutFormat a5_photo_lut_format(void) {
    if(!a5_photo_feature(A5_FEATURE_LUT)||access(A5_ACTIVE,F_OK)!=0)return A5_PHOTO_LUT_UNSUPPORTED;
    char code[3]={0};int fd=open(A5_RUN "/photo-lut.format",O_RDONLY|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0)return A5_PHOTO_LUT_UNSUPPORTED;
    ssize_t length=read(fd,code,sizeof(code));close(fd);
    if(length!=2||code[1]!='\n'||code[0]<'1'||code[0]>'4')return A5_PHOTO_LUT_UNSUPPORTED;
    return (A5PhotoLutFormat)(code[0]-'0');
}
static inline int a5_lut_supported(void) {
    return a5_photo_lut_format()!=A5_PHOTO_LUT_UNSUPPORTED;
}
static inline A5LutSetting a5_lut_active(void) {
    A5LutSetting s=a5_lut_read(A5_RUN "/photo-lut.active");
    if(!a5_lut_supported()||access(A5_LUT_ERROR,F_OK)==0||!a5_catalog_is_visible(s.id))s.id=0;
    return s;
}
static inline int a5_lut_write(unsigned id,unsigned strength) {
    if(!a5_photo_feature(A5_FEATURE_LUT))return 0;
    if((id&&!a5_catalog_is_visible(id))||strength>100||strength%10)return 0;
    A5LutSetting before=a5_lut_selected();unsigned remember=id?id:before.id;
    if(remember&&!a5_lut_remember(remember))return 0;
    char part[256],text[64];snprintf(part,sizeof(part),A5_HOME "/photo-lut.setting.%ld.part",(long)getpid());
    int n=snprintf(text,sizeof(text),"%u %u\n",id,strength);
    int fd=open(part,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd<0)return 0;
    int ok=write(fd,text,(size_t)n)==n;
    if(ok&&fsync(fd))ok=0;if(close(fd))ok=0;
    if(ok&&rename(part,A5_LUT_SETTING))ok=0;
    if(!ok)unlink(part);else unlink(A5_LUT_ERROR);
    return ok;
}
static inline void a5_lut_error(const char *reason) {
    int fd=open(A5_LUT_ERROR,O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW,0600);
    if(fd>=0){(void)write(fd,reason,strlen(reason));close(fd);}
}
static inline void a5_disarm(void) {
    unlink(A5_ACTIVE);
    int fd=open(A5_ZOOM,O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW,0600);
    if(fd>=0){(void)write(fd,"1\n",2);close(fd);}
}
static inline int a5_job_read(A5Job *job) {
    int fd=open(A5_JOB,O_RDONLY|O_NOFOLLOW);if(fd<0)return 0;
    struct stat st;int ok=!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_size==sizeof(*job)&&
        read(fd,job,sizeof(*job))==sizeof(*job);close(fd);
    if(!ok||job->magic!=A5_JOB_MAGIC||job->version!=2||
       (job->zoom!=1&&job->zoom!=2)||(job->reserved&~(7U|A5_JOB_ASPECT|A5_JOB_FORMAT_MASK))||
       ((job->reserved&A5_JOB_ASPECT)==A5_JOB_ASPECT)||
       ((job->reserved&A5_JOB_ASPECT)&&job->zoom!=1)||
       (job->lut_id&&!a5_catalog_lookup(job->lut_id,NULL))||job->lut_strength>100||job->lut_strength%10||
       (job->lut_matrix!=601&&job->lut_matrix!=709)||job->lut_limited>1||
       (!!(job->reserved&A5_JOB_LUT)!=!!job->lut_id)||
       (!!(job->reserved&A5_JOB_ROI)!=(job->zoom==2))||
       (!!(job->reserved&A5_JOB_EARLY)!=(a5_job_crop(job)!=A5_PHOTO_FULL||job->lut_id!=0))||
       job->raw[sizeof(job->raw)-1])return -1;
    if(job->reserved&A5_JOB_FORMAT_MASK) {
        A5PhotoLutFormat format=a5_job_input_format(job);
        if(format<=A5_PHOTO_LUT_L43||format>A5_PHOTO_LUT_L169)return -1;
        if(format==A5_PHOTO_LUT_L169) {
            /* Stock L 16:9 may be cropped without a LUT; a LUT job must also
             * still match the live LUT format before its snapshot is used. */
            if(job->reserved&A5_JOB_ASPECT)return -1;
            if(job->lut_id&&a5_photo_lut_format()!=format)return -1;
        } else if(job->zoom!=1||a5_job_crop(job)!=A5_PHOTO_FULL||!job->lut_id||
                  a5_photo_lut_format()!=format) return -1;
    }
    char wanted[192];snprintf(wanted,sizeof(wanted),A5_RUN "/%llu.nv12",(unsigned long long)job->token);
    if(strcmp(wanted,job->raw)||a5_clock_ns()<job->token||a5_clock_ns()-job->token>8000000000ULL)return -1;
    return 1;
}
#endif
