#define _GNU_SOURCE
#include "nv12_frame.h"
#include <sys/uio.h>
#include <unistd.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/stat.h>

static int validate(uint32_t w,uint32_t h,const A5Plane p[2],void *dst,size_t size,
                    A5Nv12Window window) {
    if(!w||!h||(w&1)||(h&1)||w>8192||h>6144||!p||!dst)return 1;
    if(!window.width||!window.height||((window.x|window.y|window.width|window.height)&1U)||
       window.x>w||window.y>h||window.width>w-window.x||window.height>h-window.y)return 1;
    uint64_t pixels=(uint64_t)window.width*window.height,required=pixels+pixels/2;
    if(size!=required)return 2;
    for(unsigned i=0;i<2;i++) {
        uint32_t rows=i?h/2:h;
        if(!p[i].address||p[i].stride<w||p[i].scanlines<rows)return 3;
        if(p[i].bytes<(uint64_t)p[i].stride*p[i].scanlines||p[i].bytes>128ULL*1024*1024)return 4;
        if(p[i].address>UINTPTR_MAX-p[i].bytes)return 5;
        uintptr_t target=(uintptr_t)dst;
        if(target>UINTPTR_MAX-size)return 5;
        if(target<p[i].address+p[i].bytes&&p[i].address<target+size)return 6;
    }
    if(p[0].address<p[1].address+p[1].bytes&&p[1].address<p[0].address+p[0].bytes)return 6;
    return 0;
}
int a5_nv12_copy(uint32_t w,uint32_t h,const A5Plane p[2],void *dst,size_t size) {
    int check=validate(w,h,p,dst,size,(A5Nv12Window){0,0,w,h});if(check)return check;
    unsigned char *out=dst;
    for(unsigned i=0;i<2;i++) {
        uint32_t rows=i?h/2:h;
        for(uint32_t row=0;row<rows;) {
            unsigned n=rows-row;if(n>256)n=256;
            struct iovec local[256],remote[256];
            for(unsigned j=0;j<n;j++) {
                local[j]=(struct iovec){out+(size_t)j*w,w};
                remote[j]=(struct iovec){(void*)(p[i].address+(uint64_t)(row+j)*p[i].stride),w};
            }
            if(process_vm_readv(getpid(),local,n,remote,n,0)!=(ssize_t)((size_t)n*w))return 7;
            out+=(size_t)n*w;row+=n;
        }
    }
    return 0;
}

int a5_nv12_copy_pipe(uint32_t w,uint32_t h,const A5Plane p[2],void *dst,size_t size) {
    return a5_nv12_copy_window_pipe(w,h,p,(A5Nv12Window){0,0,w,h},dst,size);
}

int a5_nv12_copy_window_pipe(uint32_t w, uint32_t h, const A5Plane p[2],
                            A5Nv12Window window, void *dst, size_t size) {
    int check=validate(w,h,p,dst,size,window);if(check)return check;
    int fd[2];if(pipe2(fd,O_CLOEXEC|O_NONBLOCK))return 8;
    unsigned char *out=dst;int result=0;
    for(unsigned plane=0;plane<2&&!result;plane++) {
        uint32_t rows=window.height>>plane;
        uint32_t start_row=window.y>>plane;
        for(uint32_t row=0;row<rows&&!result;row++) {
            for(uint32_t column=0;column<window.width;) {
                size_t count=window.width-column;if(count>4096)count=4096;
                const void *source=(void*)(p[plane].address+
                    (uint64_t)(start_row+row)*p[plane].stride+window.x+column);
                ssize_t wrote;
                do {wrote=write(fd[1],source,count);} while(wrote<0&&errno==EINTR);
                if(wrote!=(ssize_t)count){result=7;break;}
                size_t received=0;
                while(received<count) {
                    ssize_t got=read(fd[0],out+received,count-received);
                    if(got<0&&errno==EINTR)continue;
                    if(got<=0){result=7;break;}received+=(size_t)got;
                }
                if(result)break;
                out+=count;column+=(uint32_t)count;
            }
        }
    }
    int saved=errno;close(fd[0]);close(fd[1]);errno=saved;return result;
}

int a5_nv12_copy_selftest(void) {
    /* Nonmatching Y/UV strides, extra scanlines and sentinels expose padding
     * bugs that a tightly packed fixture cannot detect. */
    const uint32_t w=320,h=240,ys=384,us=352,yrows=256,urows=128;
    size_t ysize=(size_t)ys*yrows,usize=(size_t)us*urows,n=(size_t)w*h*3/2;
    unsigned char *src=malloc(ysize+usize),*before=malloc(ysize+usize),*out=malloc(n+16);
    if(!src||!before||!out){free(src);free(before);free(out);return 10;}
    memset(src,0xed,ysize+usize);
    for(unsigned r=0;r<h;r++)for(unsigned c=0;c<w;c++)src[(size_t)r*ys+c]=(r*13+c*7)%251;
    for(unsigned r=0;r<h/2;r++)for(unsigned c=0;c<w;c++)src[ysize+(size_t)r*us+c]=(r*3+c*11)%253;
    memcpy(before,src,ysize+usize);memset(out,0xa5,n+16);
    A5Plane planes[2]={{(uintptr_t)src,ysize,ys,yrows},{(uintptr_t)(src+ysize),usize,us,urows}};
    int result=a5_nv12_copy(w,h,planes,out,n);
    if(!result) {
        for(unsigned r=0;r<h;r++)if(memcmp(out+(size_t)r*w,src+(size_t)r*ys,w))result=11;
        for(unsigned r=0;r<h/2;r++)if(memcmp(out+(size_t)w*h+(size_t)r*w,src+ysize+(size_t)r*us,w))result=12;
        for(unsigned i=0;i<16;i++)if(out[n+i]!=0xa5)result=13;
        if(memcmp(src,before,ysize+usize))result=14;
    }
    A5Plane bad[2]={planes[0],planes[1]};bad[1].stride=w-1;
    if(a5_nv12_copy(w,h,bad,out,n)!=3)result=15;
    bad[1]=planes[1];bad[1].bytes=1;
    if(a5_nv12_copy(w,h,bad,out,n)!=4)result=16;
    bad[1]=planes[1];bad[1].address=planes[0].address;
    if(a5_nv12_copy(w,h,bad,out,n)!=6)result=17;
    bad[1]=planes[1];bad[1].address=4096;
    if(a5_nv12_copy(w,h,bad,out,n)!=7)result=18;
    if(a5_nv12_copy(w-1,h,planes,out,n)!=1)result=19;
    if(a5_nv12_copy(w,h,planes,out,n-1)!=2)result=20;
    if(a5_nv12_copy_pipe(w,h,planes,out,n))result=21;
    for(unsigned r=0;r<h;r++)if(memcmp(out+(size_t)r*w,src+(size_t)r*ys,w))result=22;
    for(unsigned r=0;r<h/2;r++)if(memcmp(out+(size_t)w*h+(size_t)r*w,src+ysize+(size_t)r*us,w))result=23;
    bad[1]=planes[1];bad[1].address=4096;
    if(a5_nv12_copy_pipe(w,h,bad,out,n)!=7)result=24;
    if(memcmp(src,before,ysize+usize))result=25;
    free(src);free(before);free(out);return result;
}

int a5_nv12_center_2x(const void *source,size_t src_size,uint32_t w,uint32_t h,void *dest,size_t dst_size) {
    if(!source||!dest||!w||!h||(w%8)||(h%8)||w>8192||h>6144)return 30;
    size_t expected=(size_t)w*h*3/2;if(src_size!=expected||dst_size!=expected/4)return 31;
    uintptr_t a=(uintptr_t)source,b=(uintptr_t)dest;
    if(a>UINTPTR_MAX-src_size||b>UINTPTR_MAX-dst_size)return 32;
    if(a<b+dst_size&&b<a+src_size)return 33;
    const unsigned char *src=source;unsigned char *dst=dest;
    uint32_t cw=w/2,ch=h/2,x=w/4,y=h/4;
    for(uint32_t row=0;row<ch;row++)memcpy(dst+(size_t)row*cw,src+(size_t)(y+row)*w+x,cw);
    size_t source_uv=(size_t)w*h,target_uv=(size_t)cw*ch;
    for(uint32_t row=0;row<ch/2;row++)memcpy(dst+target_uv+(size_t)row*cw,src+source_uv+(size_t)(y/2+row)*w+x,cw);
    return 0;
}

int a5_nv12_center_2x_file(const char *source,const char *target,int w,int h) {
    if(!source||!target||w<=0||h<=0||w%8||h%8||w>8192||h>6144)return 40;
    size_t size=(size_t)w*h*3/2;int fd=open(source,O_RDONLY|O_NOFOLLOW);struct stat st;
    if(fd<0)return 41;
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||(uint64_t)st.st_size!=size){close(fd);return 42;}
    unsigned char *src=malloc(size),*dst=malloc(size/4);int rc=src&&dst?0:43;size_t at=0;
    while(!rc&&at<size){ssize_t n=read(fd,src+at,size-at);if(n<0&&errno==EINTR)continue;if(n<=0){rc=44;break;}at+=(size_t)n;}
    close(fd);
    if(!rc)rc=a5_nv12_center_2x(src,size,(uint32_t)w,(uint32_t)h,dst,size/4);
    free(src);if(rc){free(dst);return rc;}
    fd=open(target,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd<0){free(dst);return 45;}
    at=0;while(at<size/4){ssize_t n=write(fd,dst+at,size/4-at);if(n<0&&errno==EINTR)continue;if(n<=0){rc=46;break;}at+=(size_t)n;}
    if(!rc&&fsync(fd))rc=47;if(close(fd)&&!rc)rc=48;
    free(dst);if(rc)unlink(target);return rc;
}
