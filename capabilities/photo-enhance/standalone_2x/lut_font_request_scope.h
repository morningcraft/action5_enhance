#ifndef A5_LUT_FONT_REQUEST_SCOPE_H
#define A5_LUT_FONT_REQUEST_SCOPE_H
#include <stdint.h>
#include <stddef.h>
#include <string.h>

/* Both hash-gated GUI binaries have the same 560-byte RefreshFont body.
 * It holds self in callee-saved x19 while its font lookup tail-calls the
 * resource loader. Unknown callsites never cause a self-hint dereference. */
static inline void *a5_scope_ptr(const void *p,unsigned offset) {
    void *out;memcpy(&out,(const char*)p+offset,sizeof(out));return out;
}
static inline int a5_lut_font_request_owned(uintptr_t caller,uintptr_t refresh,
                                           void *text_class,void *page,void *hint) {
    if(!refresh||caller<refresh||caller-refresh>=560||!text_class||!page||!hint||
       ((uintptr_t)hint&(sizeof(void*)-1))||a5_scope_ptr(hint,0x18)!=text_class)return 0;
    void *left=(char*)page+0x6f8,*right=(char*)page+0xe38;
    for(unsigned i=0;i<12&&hint;i++) {
        /* OFF detaches lists from their page. Their identities stay owned. */
        if(hint==page||hint==left||hint==right)return 1;
        hint=a5_scope_ptr(hint,0x30);
    }
    return 0;
}
#endif
