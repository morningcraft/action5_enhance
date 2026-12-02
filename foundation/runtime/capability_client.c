#define _GNU_SOURCE
#include "a5_foundation_slots.h"
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/mman.h>
#include <fcntl.h>
#include <pthread.h>
#include <poll.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#define LIMIT (16U*1024U*1024U)
#ifdef __APPLE__
#define SEND_FLAGS 0
#else
#define SEND_FLAGS MSG_NOSIGNAL
#endif
#define MAGIC 0x41355332U
/* Little-endian wire words; the supported host and camera ABIs are LE. */
struct Message {uint32_t magic,abi,slot,width,height,format,mode,size,capacity,name_size,meta_size;};
struct Reply {int32_t code;uint32_t size,abi,x,y,width,height;};
struct A5FoundationSession {int fd;unsigned char *input,*output;pthread_mutex_t lock;};
static uint64_t ns(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;return (uint64_t)t.tv_sec*1000000000ULL+t.tv_nsec;}
static int transfer(int fd,void *data,size_t size,int writing,uint64_t deadline){
 size_t at=0;
 while(at<size){
  uint64_t now=ns();if(!now||now>=deadline)return A5_ETIMEOUT;
  struct pollfd p={fd,writing?POLLOUT:POLLIN,0};
  int ms=(int)((deadline-now+999999)/1000000);int r=poll(&p,1,ms);
  if(r<0&&errno==EINTR)continue;if(r<=0)return A5_ETIMEOUT;
  ssize_t n=writing?send(fd,(char*)data+at,size-at,SEND_FLAGS):recv(fd,(char*)data+at,size-at,0);
  if(n<0&&(errno==EINTR||errno==EAGAIN))continue;if(n<=0)return A5_EINTERNAL;at+=(size_t)n;
 }
 return 0;
}
A5FoundationSession *a5_foundation_open(const char *path){
 struct stat st;if(!path||strlen(path)>=sizeof(((struct sockaddr_un*)0)->sun_path)||lstat(path,&st)||!S_ISSOCK(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&0777)!=0600)return NULL;
 int fd=socket(AF_UNIX,SOCK_STREAM,0);if(fd<0)return NULL;
 if(fcntl(fd,F_SETFD,FD_CLOEXEC)){close(fd);return NULL;}
 struct sockaddr_un addr={0};addr.sun_family=AF_UNIX;strcpy(addr.sun_path,path);
 fcntl(fd,F_SETFL,fcntl(fd,F_GETFL)|O_NONBLOCK);
 if(connect(fd,(struct sockaddr*)&addr,sizeof(addr))){
  if(errno!=EINPROGRESS&&errno!=EAGAIN){close(fd);return NULL;}
  struct pollfd p={fd,POLLOUT,0};int error=0;socklen_t length=sizeof(error);
  if(poll(&p,1,2000)<=0||getsockopt(fd,SOL_SOCKET,SO_ERROR,&error,&length)||error){close(fd);return NULL;}
 }
#ifdef __APPLE__
 uid_t uid;gid_t gid;if(getpeereid(fd,&uid,&gid)||uid!=geteuid()){close(fd);return NULL;}
 int yes=1;(void)setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&yes,sizeof(yes));
#else
 struct ucred peer;socklen_t length=sizeof(peer);if(getsockopt(fd,SOL_SOCKET,SO_PEERCRED,&peer,&length)||peer.uid!=geteuid()){close(fd);return NULL;}
#endif
 char byte=0;struct iovec iov={&byte,1};char control[CMSG_SPACE(sizeof(int)*2)]={0};
 struct msghdr message={0};message.msg_iov=&iov;message.msg_iovlen=1;message.msg_control=control;message.msg_controllen=sizeof(control);
 struct pollfd ready={fd,POLLIN,0};if(poll(&ready,1,2000)<=0){close(fd);return NULL;}
 if(recvmsg(fd,&message,0)!=1||byte!='S'||message.msg_flags&(MSG_CTRUNC|MSG_TRUNC)){close(fd);return NULL;}
 struct cmsghdr *c=CMSG_FIRSTHDR(&message);
 if(!c||c->cmsg_level!=SOL_SOCKET||c->cmsg_type!=SCM_RIGHTS||c->cmsg_len!=CMSG_LEN(sizeof(int)*2)){close(fd);return NULL;}
 int fds[2];memcpy(fds,CMSG_DATA(c),sizeof(fds));
 for(int i=0;i<2;i++)if(fstat(fds[i],&st)||!S_ISREG(st.st_mode)||st.st_size!=LIMIT){close(fds[0]);close(fds[1]);close(fd);return NULL;}
 unsigned char *input=mmap(NULL,LIMIT,PROT_READ|PROT_WRITE,MAP_SHARED,fds[0],0);
 unsigned char *output=mmap(NULL,LIMIT,PROT_READ,MAP_SHARED,fds[1],0);close(fds[0]);close(fds[1]);
 if(input==MAP_FAILED||output==MAP_FAILED){if(input!=MAP_FAILED)munmap(input,LIMIT);if(output!=MAP_FAILED)munmap(output,LIMIT);close(fd);return NULL;}
 A5FoundationSession *s=calloc(1,sizeof(*s));if(!s){munmap(input,LIMIT);munmap(output,LIMIT);close(fd);return NULL;}
 s->fd=fd;s->input=input;s->output=output;pthread_mutex_init(&s->lock,NULL);fcntl(fd,F_SETFL,fcntl(fd,F_GETFL)|O_NONBLOCK);return s;
}
void a5_foundation_close(A5FoundationSession *s){if(!s)return;close(s->fd);munmap(s->input,LIMIT);munmap(s->output,LIMIT);pthread_mutex_destroy(&s->lock);free(s);}
static int invoke(A5FoundationSession *s,struct Message *m,const void *data,const char *name,const char *meta,struct Reply *out,void *destination,unsigned ms){
 if(!s)return A5_ENOSYS;if(pthread_mutex_trylock(&s->lock))return A5_EBUSY;
 if(s->fd<0){pthread_mutex_unlock(&s->lock);return A5_ENOSYS;}
 uint64_t deadline=ns()+(uint64_t)ms*1000000ULL;int rc=0;
 if(m->size>LIMIT||m->capacity>LIMIT||m->name_size>64||m->meta_size>16384||m->size>LIMIT-m->name_size-m->meta_size){rc=A5_ESIZE;goto done;}
 if(m->size)memcpy(s->input,data,m->size);
 if(m->name_size)memcpy(s->input+m->size,name,m->name_size);
 if(m->meta_size)memcpy(s->input+m->size+m->name_size,meta,m->meta_size);
 m->magic=MAGIC;m->abi=1;
 rc=transfer(s->fd,m,sizeof(*m),1,deadline);if(!rc)rc=transfer(s->fd,out,sizeof(*out),0,deadline);
 if(rc){close(s->fd);s->fd=-1;goto done;}
 if(out->size>m->capacity){rc=A5_ESIZE;goto done;}
 rc=out->code;if(!rc&&out->size&&destination)memcpy(destination,s->output,out->size);
 done:pthread_mutex_unlock(&s->lock);return rc;
}
static int overlap(const void *a,size_t an,const void *b,size_t bn){uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;if(an>UINTPTR_MAX-x||bn>UINTPTR_MAX-y)return 1;return x<y+bn&&y<x+an;}
int a5_foundation_preview(A5FoundationSession *s,A5PreviewRequest *r){
 if(!r||r->abi!=1)return A5_EINVAL;r->out_size=0;
 if(!r->data||r->size>LIMIT||r->out_capacity>LIMIT||(!r->out&&r->out_capacity)||overlap(r->data,r->size,r->out,r->out_capacity))return A5_EINVAL;
 struct Message m={.slot=2,.width=r->width,.height=r->height,.format=r->pixel_format,.size=(uint32_t)r->size,.capacity=(uint32_t)r->out_capacity};struct Reply out={0};
 int rc=invoke(s,&m,r->data,NULL,NULL,&out,r->out,8);if(!rc&&out.size)r->out_size=out.size;return rc;
}
int a5_foundation_jpeg_budget(A5FoundationSession *s,A5JpegRequest *r,unsigned ms){
 if(r)r->out_size=0;if(!ms||ms>80)return A5_EINVAL;
 if(!r||r->abi!=1)return A5_EINVAL;r->out_size=0;
 if(!r->data||r->size>LIMIT||r->out_capacity>LIMIT||(!r->out&&r->out_capacity)||overlap(r->data,r->size,r->out,r->out_capacity))return A5_EINVAL;
 size_t meta=r->metadata_json?strnlen(r->metadata_json,16385):0;if(meta>16384)return A5_ESIZE;
 struct Message m={.slot=1,.width=r->width,.height=r->height,.size=(uint32_t)r->size,.capacity=(uint32_t)r->out_capacity,.meta_size=(uint32_t)meta};struct Reply out={0};
 int rc=invoke(s,&m,r->data,NULL,r->metadata_json,&out,r->out,ms);if(!rc&&out.size)r->out_size=out.size;return rc;
}
int a5_foundation_geometry(A5FoundationSession *s,const A5GeometryRequest *r,A5GeometryResult *result){
 if(!r||!result||r->abi!=1||result->abi!=1)return A5_EINVAL;
 struct Message m={.slot=16,.width=r->width,.height=r->height,.mode=r->mode};struct Reply out={0};
 int rc=invoke(s,&m,NULL,NULL,NULL,&out,NULL,1);
 if(!rc){if(out.abi!=1||!out.width||!out.height||out.width>r->width||out.height>r->height||out.x>r->width-out.width||out.y>r->height-out.height)return A5_ESIZE;
 *result=(A5GeometryResult){1,out.x,out.y,out.width,out.height};}return rc;
}
int a5_foundation_command(A5FoundationSession *s,const char *name,const char *input,char *output,size_t capacity){
 if(!name||!input||!output||!capacity||capacity>16384)return A5_EINVAL;
 size_t n=strnlen(name,65),meta=strnlen(input,16385);if(n>64||meta>16384)return A5_ESIZE;
 struct Message m={.slot=8,.capacity=(uint32_t)(capacity-1),.name_size=(uint32_t)n,.meta_size=(uint32_t)meta};struct Reply out={0};
 int rc=invoke(s,&m,NULL,name,input,&out,output,5000);if(!rc)output[out.size]=0;return rc;
}

int a5_foundation_gui(A5FoundationSession *s,const A5GuiContext *context){
 if(!context||context->abi!=1||context->user||!context->package_id)return A5_EINVAL;
 size_t count=strnlen(context->package_id,49);if(!count||count>48)return A5_EINVAL;
 struct Message m={.slot=4,.name_size=(uint32_t)count};struct Reply out={0};
 return invoke(s,&m,NULL,context->package_id,NULL,&out,NULL,100);
}

int a5_foundation_jpeg(A5FoundationSession *s,A5JpegRequest *r){return a5_foundation_jpeg_budget(s,r,80);}
int a5_foundation_gui_model(A5FoundationSession *s,const char *package,const char *input,char *output,size_t capacity,int event){
 if(!package||!input||!output||!capacity||capacity>32768||(event!=0&&event!=1))return A5_EINVAL;
 size_t n=strnlen(package,49),meta=strnlen(input,16385);if(!n||n>48||meta>16384)return A5_ESIZE;
 struct Message m={.slot=4,.mode=event?2:1,.capacity=(uint32_t)(capacity-1),.name_size=(uint32_t)n,.meta_size=(uint32_t)meta};struct Reply out={0};
 int rc=invoke(s,&m,NULL,package,input,&out,output,event?20:100);if(!rc)output[out.size]=0;return rc;
}
