/* Only the already accepted JPEG new-sample call site is intercepted. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <string.h>
#include "runtime.h"
#include "sdk_bridge.h"
extern void *a5_jpeg_return(void *,void *);
void *gst_sample_get_buffer(void *sample) {
    void *(*real)(void*)=dlsym(RTLD_NEXT,"gst_sample_get_buffer");
    void *b=real(sample);if(!b||access(A5_ACTIVE,F_OK))return b;
    Dl_info caller={0};void *ret=__builtin_return_address(0);
    if(!dladdr(ret,&caller)||!caller.dli_fname||!strstr(caller.dli_fname,"libgst_frwk_base"))return b;
    uintptr_t off=(uintptr_t)ret-(uintptr_t)caller.dli_fbase;
    if(off<0xb220||off>=0xb720)return b;
    return a5_sdk_jpeg_packet(sample,a5_jpeg_return(sample,b));
}
