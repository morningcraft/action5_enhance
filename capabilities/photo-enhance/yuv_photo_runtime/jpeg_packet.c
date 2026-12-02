#include "jpeg_packet.h"
#include <stdlib.h>
#include <string.h>
#define LIMIT (128U*1024U*1024U)
static uint32_t be32(const unsigned char *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static void put32(unsigned char *p,uint32_t n){p[0]=n>>24;p[1]=n>>16;p[2]=n>>8;p[3]=n;}
int a5_jpeg_info(const unsigned char *p,size_t n,unsigned *w,unsigned *h) {
 if(!p||!w||!h||n<4||n>LIMIT||p[0]!=255||p[1]!=216||p[n-2]!=255||p[n-1]!=217)return 1;
 size_t at=2;
 while(at+4<=n) {
  if(p[at++]!=255)return 2;while(at<n&&p[at]==255)at++;
  if(at>=n)return 2;unsigned marker=p[at++];
  if(marker==0xd9||marker==0xda)return 3;
  if(marker==1||(marker>=0xd0&&marker<=0xd7))continue;
  size_t len=((size_t)p[at]<<8)|p[at+1];if(len<2||len>n-at)return 4;
  if(marker==0xc0||marker==0xc2) {
   if(len<8||p[at+2]!=8)return 5;
   *h=((unsigned)p[at+3]<<8)|p[at+4];*w=((unsigned)p[at+5]<<8)|p[at+6];
   return *w&&*h?0:6;
  }
  at+=len;
 }
 return 7;
}
int a5_packet_parse(const unsigned char *data,size_t size,A5JpegPart parts[3]) {
 if(!data||!parts||size<24||size>LIMIT)return 10;
 uint64_t previous=23;
 for(unsigned i=0;i<3;i++) {
  uint64_t start=be32(data+i*8),end=be32(data+i*8+4);
  if(start<24||start<=previous||end<start||end>=size)return 11;
  A5JpegPart p={data+start,(size_t)(end-start+1),0,0};
  if(a5_jpeg_info(p.data,p.size,&p.width,&p.height))return 12;
  parts[i]=p;previous=end;
 }
 return 0;
}
int a5_packet_build(const A5JpegPart parts[3],unsigned char **data,size_t *size) {
 if(!parts||!data||!size)return 20;*data=NULL;*size=0;
 size_t total=24;
 for(unsigned i=0;i<3;i++) {
  unsigned w,h;
  if(a5_jpeg_info(parts[i].data,parts[i].size,&w,&h))return 21;
  if(parts[i].size>LIMIT-total)return 22;total+=parts[i].size;
 }
 unsigned char *result=malloc(total);if(!result)return 23;
 size_t at=24;
 for(unsigned i=0;i<3;i++) {
  put32(result+i*8,(uint32_t)at);put32(result+i*8+4,(uint32_t)(at+parts[i].size-1));
  memcpy(result+at,parts[i].data,parts[i].size);at+=parts[i].size;
 }
 *data=result;*size=total;return 0;
}
int a5_packet_replace_main(const unsigned char *packet,size_t packet_size,const unsigned char *jpeg,size_t jpeg_size,
                          unsigned w,unsigned h,unsigned char **output,size_t *output_size) {
 A5JpegPart parts[3];int rc=a5_packet_parse(packet,packet_size,parts);if(rc)return rc;
 unsigned gotw,goth;if(a5_jpeg_info(jpeg,jpeg_size,&gotw,&goth)||gotw!=w||goth!=h)return 30;
 parts[0]=(A5JpegPart){jpeg,jpeg_size,w,h};return a5_packet_build(parts,output,output_size);
}
