#define _GNU_SOURCE
#include "lut_menu_font.h"

#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

enum { A5_FONT_MAGIC=0x666e7465U, A5_FONT_MAX_VERSIONS=64, A5_FONT_MAX_RANGES=4096,
       A5_FONT_MAX_EXTRA=2048, A5_FONT_RANGE_BYTES=12, A5_FONT_BASES=4,
       A5_FONT_BASE_38=0, A5_FONT_BASE_48=1, A5_FONT_BASE_20=2, A5_FONT_BASE_32=3, A5_FONT_DIAG_MAX_EVENTS=32,
       A5_FONT_DIAG_OTHER_MAX=4, A5_FONT_DIAG_TARGET_SAMPLES=10 };

typedef struct {
    uint32_t magic,reserved;
    void *sources;
    void *ranges;
    uint32_t source_count,range_count,unit,pad;
    void *name;
} A5RawFont;
typedef struct { uint16_t first,last; uint32_t zero,source; } A5Range;
_Static_assert(sizeof(A5RawFont)==48,"TTFE raw font ABI");
_Static_assert(sizeof(A5Range)==A5_FONT_RANGE_BYTES,"TTFE range ABI");
typedef struct {
    void *descriptor;
    A5RawFont *raw;
    A5Range *ranges;
    uint32_t range_count;
    const char *expected_name;
    int available;
} A5FontBase;
typedef struct {
    int occupied;
    uint8_t base_index;
    uint64_t key;
    uint16_t chars[A5_FONT_MAX_EXTRA];
    uint32_t char_count;
    A5RawFont *raw;
    A5Range *ranges;
    void *managed;
    char name[48];
} A5FontVersion;

static A5LutMenuFontApi api;
static A5FontBase bases[A5_FONT_BASES] = {
    [A5_FONT_BASE_20]={.expected_name="FontsSize20ZH"},
    [A5_FONT_BASE_32]={.expected_name="FontsSize32ZH"},
    [A5_FONT_BASE_38]={.expected_name="FontsSize38ZH"},
    [A5_FONT_BASE_48]={.expected_name="FontsSize48ZH"},
};
static A5FontVersion versions[A5_FONT_MAX_VERSIONS];
static A5FontVersion *current[A5_FONT_BASES];
static int initialized,disabled;
static uint32_t requested_missing,applied_views,last_missing_glyphs,skipped_nonbmp,override_calls;
static uint16_t last_missing_cp;
static int active;
static char last_error[96];
/* Diagnostics are only emitted when the existing explicit runtime flag is
 * present.  An open session has a strict cap so EwLoadResource redraw traffic
 * can never turn this into a per-frame log. */
static uint64_t diagnostic_generation,diagnostic_session;
static uint32_t diagnostic_events,diagnostic_suppressed,diagnostic_other_reports;
static uint32_t diagnostic_target_reports[A5_FONT_BASES];
typedef struct { void *descriptor,*managed,*raw; int active; } A5FontTraceKey;
static A5FontTraceKey trace_keys[64];
static uint32_t trace_key_count;

static unsigned base_size(uint32_t base_index) {
    static const unsigned sizes[A5_FONT_BASES]={
        [A5_FONT_BASE_38]=38,[A5_FONT_BASE_48]=48,[A5_FONT_BASE_20]=20,[A5_FONT_BASE_32]=32};
    return base_index<A5_FONT_BASES?sizes[base_index]:0;
}

static void note(const char *s) { snprintf(last_error,sizeof(last_error),"%s",s?s:""); }
static int diag_enabled(void) {
    return api.trace&&access("/run/a5-2x/diagnostics-enabled",F_OK)==0;
}
static void diag_retain(const char *message) {
    /* Retention is separately opt-in.  One GUI process owns one file; keep
     * only a small tail so a persistent investigation cannot grow with UI
     * activity.  Errors deliberately stay invisible to the render path. */
    if(access("/run/a5-2x/diagnostics-retain",F_OK)!=0||!message)return;
    char path[128];snprintf(path,sizeof(path),"/data/local/a5-2x/font-diagnostic-%ld.log",(long)getpid());
    struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);
    char line[576];int n=snprintf(line,sizeof(line),"%llu pid=%ld %s\n",
        (unsigned long long)ts.tv_sec*1000000000ULL+(unsigned long long)ts.tv_nsec,(long)getpid(),message);
    if(n<=0)return;size_t want=(size_t)n;if(want>=sizeof(line))want=sizeof(line)-1;
    int fd=open(path,O_RDWR|O_CREAT|O_CLOEXEC,0600);if(fd<0)return;
    enum { RETAIN_BYTES=16384 };char tail[RETAIN_BYTES];struct stat st;
    if(!fstat(fd,&st)&&st.st_size+(off_t)want>RETAIN_BYTES){
        size_t keep=RETAIN_BYTES>want?RETAIN_BYTES-want:0;
        off_t start=st.st_size>(off_t)keep?st.st_size-(off_t)keep:0;
        ssize_t got=keep?pread(fd,tail,keep,start):0;
        size_t used=got>0?(size_t)got:0,drop=0;
        while(drop<used&&tail[drop]!='\n')drop++;if(drop<used)drop++;
        if(ftruncate(fd,0)!=0){close(fd);return;}
        (void)lseek(fd,0,SEEK_SET);if(drop<used)(void)write(fd,tail+drop,used-drop);
    }
    (void)lseek(fd,0,SEEK_END);(void)write(fd,line,want);(void)fsync(fd);close(fd);
}
static void diag(const char *kind,const char *format,...) {
    if(!diag_enabled()||!diagnostic_session)return;
    if(diagnostic_events>=A5_FONT_DIAG_MAX_EVENTS){diagnostic_suppressed++;return;}
    diagnostic_events++;
    char detail[320],message[512];va_list ap;
    va_start(ap,format);vsnprintf(detail,sizeof(detail),format,ap);va_end(ap);
    snprintf(message,sizeof(message),
        "LUT_FONT_DIAG kind=%s session=%llu generation=%llu event=%u %s",
        kind?kind:"-",(unsigned long long)diagnostic_session,
        (unsigned long long)diagnostic_generation,diagnostic_events,detail);
    api.trace(message);diag_retain(message);
}

static uint64_t hash_chars(const uint16_t *chars,uint32_t count) {
    uint64_t h=1469598103934665603ULL;
    for(uint32_t i=0;i<count;i++){h^=chars[i];h*=1099511628211ULL;}
    return h;
}
static int contains(const A5Range *ranges,uint32_t count,uint16_t cp,A5Range *match) {
    uint32_t lo=0,hi=count;
    while(lo<hi){uint32_t mid=lo+(hi-lo)/2;const A5Range *r=&ranges[mid];
        if(cp<r->first)hi=mid;else if(cp>r->last)lo=mid+1;else {if(match)*match=*r;return 1;}}
    return 0;
}
static int add_char(uint16_t *chars,uint32_t *count,uint16_t cp) {
    uint32_t i=0;while(i<*count&&chars[i]<cp)i++;
    if(i<*count&&chars[i]==cp)return 1;
    if(*count>=A5_FONT_MAX_EXTRA)return 0;
    memmove(chars+i+1,chars+i,(*count-i)*sizeof(*chars));chars[i]=cp;(*count)++;return 1;
}
static int collect_utf8(const A5FontBase *base,const char *s,uint16_t *chars,uint32_t *count) {
    const unsigned char *p=(const unsigned char *)s;
    while(*p){uint32_t cp;unsigned n;
        if(*p<0x80){cp=*p++;n=0;} else if(*p>=0xc2&&*p<=0xdf){cp=*p++&31;n=1;}
        else if(*p>=0xe0&&*p<=0xef){cp=*p++&15;n=2;}
        else if(*p>=0xf0&&*p<=0xf4){cp=*p++&7;n=3;} else return 0;
        while(n--){if((*p&0xc0)!=0x80)return 0;cp=(cp<<6)|(*p++&63);}
        if(cp>0xffff){skipped_nonbmp++;continue;} /* TTFE target is BMP. */
        /* Preserve the stock ASCII fallback face.  Display-only U+FF05 is
         * handled like the other added Unicode glyphs; ASCII '%' itself is
         * an EwParseFlowString control, so a font range cannot make it literal. */
        if(cp>=0x80&&!contains(base->ranges,base->range_count,(uint16_t)cp,NULL)&&
           !add_char(chars,count,(uint16_t)cp))return 0;
    }
    return 1;
}
static int validate_base(A5FontBase *base,void *descriptor) {
    if(!base||!descriptor)return 0;
    uintptr_t *entry=(uintptr_t *)descriptor-2;
    A5RawFont *raw=(A5RawFont *)entry[1];
    if(!raw||raw->magic!=A5_FONT_MAGIC||!raw->sources||!raw->ranges||
       !raw->name||raw->source_count!=2||!raw->range_count||
       raw->range_count>A5_FONT_MAX_RANGES||raw->unit!=16||strcmp((const char *)raw->name,base->expected_name))return 0;
    A5Range *ranges=(A5Range *)raw->ranges;
    for(uint32_t i=0;i<raw->range_count;i++) {
        if(ranges[i].first>ranges[i].last||(i&&ranges[i-1].last>=ranges[i].first))return 0;
    }
    A5Range self={0};if(!contains(ranges,raw->range_count,0x81ea,&self)||self.zero||self.source!=1)return 0;
    base->descriptor=descriptor;base->raw=raw;base->ranges=ranges;base->range_count=raw->range_count;base->available=1;return 1;
}
int a5_lut_menu_font_init(const A5LutMenuFontApi *in) {
    if(initialized)return !disabled;
    if(!in||!in->new_object||!in->lock_object||!in->resources_font_init||!in->glyph_available||
       !in->resources_font_class||!in->font48_zh_descriptor) {note("init:missing-symbol");disabled=1;initialized=1;return 0;}
    api=*in;initialized=1;
    if(!validate_base(&bases[A5_FONT_BASE_48],api.font48_zh_descriptor)) {note("init:bad-font48zh");disabled=1;return 0;}
    (void)validate_base(&bases[A5_FONT_BASE_38],api.font38_zh_descriptor);
    (void)validate_base(&bases[A5_FONT_BASE_20],api.font20_zh_descriptor);
    (void)validate_base(&bases[A5_FONT_BASE_32],api.font32_zh_descriptor);
    return 1;
}
static A5FontVersion *find_or_make(uint32_t base_index,const uint16_t *chars,uint32_t count) {
    A5FontBase *base=&bases[base_index];uint64_t key=hash_chars(chars,count)^(0x9e3779b97f4a7c15ULL*(base_index+1));
    for(uint32_t i=0;i<A5_FONT_MAX_VERSIONS;i++)if(versions[i].occupied&&versions[i].base_index==base_index&&versions[i].key==key&&versions[i].char_count==count&&!memcmp(versions[i].chars,chars,count*sizeof(*chars)))return versions[i].managed?&versions[i]:NULL;
    A5FontVersion *v=NULL;for(uint32_t i=0;i<A5_FONT_MAX_VERSIONS;i++)if(!versions[i].occupied){v=&versions[i];break;}if(!v){note("prepare:version-cap");return NULL;}
    if(base->range_count+count>A5_FONT_MAX_RANGES){note("prepare:range-cap");return NULL;}
    v->occupied=1;v->base_index=(uint8_t)base_index;v->key=key;v->char_count=count;memcpy(v->chars,chars,count*sizeof(*chars));
    v->ranges=calloc(base->range_count+count,sizeof(*v->ranges));v->raw=calloc(1,sizeof(*v->raw));
    if(!v->ranges||!v->raw){note("prepare:alloc");goto bad;}
    uint32_t a=0,b=0,o=0;
    while(a<base->range_count||b<count){
        if(b==count||(a<base->range_count&&base->ranges[a].first<chars[b]))v->ranges[o++]=base->ranges[a++];
        else {v->ranges[o++]=(A5Range){chars[b],chars[b],0,1};b++;}
    }
    *v->raw=*base->raw;v->raw->ranges=v->ranges;v->raw->range_count=o;
    snprintf(v->name,sizeof(v->name),"A5LUT-%u-%02u-%08x",base_size(base_index),(unsigned)(v-versions),(unsigned)key);
    v->raw->name=v->name;
    v->managed=api.new_object(api.resources_font_class,NULL);if(!v->managed){note("prepare:new-object");goto bad;}
    api.lock_object(v->managed);api.resources_font_init(v->managed,v->raw);
    void *raw=*(void **)((char *)v->managed+0x28);if(!raw){note("prepare:no-raw-font");goto bad;}
    for(uint32_t i=0;i<count;i++)if(!api.glyph_available(raw,chars[i])){
        last_missing_glyphs++;last_missing_cp=chars[i];
        diag("glyph-unavailable","size=%u cp=%04x source=synthetic raw=%p managed=%p version=%u",
             base_size(base_index),chars[i],raw,v->managed,(unsigned)(v-versions));
    }
    note(last_missing_glyphs?"prepare:some-glyphs-unavailable":"");return v;
bad:
    /* A locked managed object is intentionally retained: freeing it would
     * require an unproven EW lifecycle path.  It is unusable and never chosen. */
    v->managed=NULL;return NULL;
}
int a5_lut_menu_font_prepare(const char *const *labels,uint32_t count,
                             const char *const *extra_labels,uint32_t extra_count) {
    if(disabled||!initialized||!labels||count>100||(!extra_labels&&extra_count)||extra_count>10){if(!disabled)note("prepare:bad-input");return 0;}
    last_missing_glyphs=0;last_missing_cp=0;skipped_nonbmp=0;
    requested_missing=0;int any=0;
    for(uint32_t base_index=0;base_index<A5_FONT_BASES;base_index++) {
        A5FontBase *base=&bases[base_index];if(!base->available){current[base_index]=NULL;continue;}
        uint16_t chars[A5_FONT_MAX_EXTRA];uint32_t char_count=0;
        for(uint32_t i=0;i<count;i++)if(!labels[i]||!collect_utf8(base,labels[i],chars,&char_count)){note("prepare:bad-label");return 0;}
        for(uint32_t i=0;i<extra_count;i++)if(!extra_labels[i]||!collect_utf8(base,extra_labels[i],chars,&char_count)){note("prepare:bad-extra-label");return 0;}
        requested_missing+=char_count;
        if(!char_count){current[base_index]=NULL;any=1;continue;}
        A5FontVersion *v=find_or_make(base_index,chars,char_count);if(!v)return 0;
        current[base_index]=v;any=1;
    }
    return any;
}
void a5_lut_menu_font_apply(void *page) {
    /* Retained only for ABI compatibility with older diagnostics.  Imperative
     * row writes were disproved: native font refresh re-bound them in a loop. */
    (void)page;
}
void a5_lut_menu_font_begin_session(uint64_t generation) {
    diagnostic_generation=generation;diagnostic_session++;diagnostic_events=0;diagnostic_suppressed=0;trace_key_count=0;diagnostic_other_reports=0;
    memset(diagnostic_target_reports,0,sizeof(diagnostic_target_reports));
    diag("session","active=%d current20=%p/%u current38=%p/%u current48=%p/%u",active,
         current[A5_FONT_BASE_20]?current[A5_FONT_BASE_20]->managed:NULL,
         current[A5_FONT_BASE_20]?current[A5_FONT_BASE_20]->char_count:0,
         current[A5_FONT_BASE_38]?current[A5_FONT_BASE_38]->managed:NULL,
         current[A5_FONT_BASE_38]?current[A5_FONT_BASE_38]->char_count:0,
         current[A5_FONT_BASE_48]?current[A5_FONT_BASE_48]->managed:NULL,
         current[A5_FONT_BASE_48]?current[A5_FONT_BASE_48]->char_count:0);
}
void a5_lut_menu_font_set_active(int value) { active=value?1:0; }
void a5_lut_menu_font_trace_request(void *descriptor,void *resource_class,void *caller) {
    /* This deliberately observes only native Font resource lookups.  It does
     * not allocate, resolve a replacement, or mutate an Embedded Wizard view. */
    if(!diag_enabled()||!diagnostic_session||resource_class!=api.resources_font_class)return;
    int base_index=descriptor==bases[A5_FONT_BASE_20].descriptor?A5_FONT_BASE_20:
                   descriptor==bases[A5_FONT_BASE_38].descriptor?A5_FONT_BASE_38:
                   descriptor==bases[A5_FONT_BASE_48].descriptor?A5_FONT_BASE_48:-1;
    A5FontVersion *selected=base_index>=0?current[base_index]:NULL;
    int override=!disabled&&active&&selected&&base_index<=A5_FONT_BASE_48;
    int seen=0;for(uint32_t i=0;i<trace_key_count;i++)if(trace_keys[i].descriptor==descriptor&&trace_keys[i].active==active&&trace_keys[i].managed==(selected?selected->managed:NULL)&&trace_keys[i].raw==(selected?selected->raw:NULL)){seen=1;break;}
    if(base_index<0) {if(diagnostic_other_reports>=A5_FONT_DIAG_OTHER_MAX)return;diagnostic_other_reports++;}
    else if(diagnostic_target_reports[base_index]>=A5_FONT_DIAG_TARGET_SAMPLES&&seen)return;
    if(trace_key_count<sizeof(trace_keys)/sizeof(trace_keys[0])&&!seen)trace_keys[trace_key_count++]=(A5FontTraceKey){descriptor,selected?selected->managed:NULL,selected?selected->raw:NULL,active};
    Dl_info desc_info={0},caller_info={0};
    (void)dladdr(descriptor,&desc_info);if(caller)(void)dladdr(caller,&caller_info);
    const char *raw_name=selected&&selected->raw&&selected->raw->name?
        (const char *)selected->raw->name:"-";
    if(base_index>=0)diagnostic_target_reports[base_index]++;
    diag(base_index>=0?"resource-target":"resource-other",
        "descriptor=%p descriptor_symbol=%s descriptor_base=%p font_base=%d font_size=%u sample=%u/%u other=%u/%u active=%d current_managed=%p current_raw=%p current_raw_name=%s override=%d caller=%p caller_symbol=%s caller_base=%p",
        descriptor,desc_info.dli_sname?desc_info.dli_sname:"-",desc_info.dli_fbase,base_index,
        base_index>=0?base_size((uint32_t)base_index):0,
        base_index>=0?diagnostic_target_reports[base_index]:0,A5_FONT_DIAG_TARGET_SAMPLES,diagnostic_other_reports,A5_FONT_DIAG_OTHER_MAX,
        active,selected?selected->managed:NULL,selected?selected->raw:NULL,raw_name,override,caller,
        caller_info.dli_sname?caller_info.dli_sname:"-",caller_info.dli_fbase);
}
void *a5_lut_menu_font_resolve(void *descriptor,void *resource_class) {
    a5_lut_menu_font_trace_request(descriptor,resource_class,NULL);
    if(!disabled&&active&&resource_class==api.resources_font_class) {
        /* Keep the private HUD fonts out of the native menu resolver. */
        for(uint32_t i=A5_FONT_BASE_38;i<=A5_FONT_BASE_48;i++)if(descriptor==bases[i].descriptor&&current[i]){
            override_calls++;return current[i]->managed;
        }
    }
    return NULL;
}
void *a5_lut_menu_font_get(unsigned size) {
    uint32_t base_index;
    switch(size) {
    case 20: base_index=A5_FONT_BASE_20;break;
    case 32: base_index=A5_FONT_BASE_32;break;
    case 38: base_index=A5_FONT_BASE_38;break;
    case 48: base_index=A5_FONT_BASE_48;break;
    default: return NULL;
    }
    return !disabled&&current[base_index]?current[base_index]->managed:NULL;
}
int a5_lut_menu_font_status(char *out,uint32_t cap) {
    uint32_t used=0;for(uint32_t i=0;i<A5_FONT_MAX_VERSIONS;i++)used+=versions[i].occupied;
    if(!out||!cap)return -1;
    int n=snprintf(out,cap,"initialized=%d disabled=%d active=%d versions=%u base20=%d/%u base38=%d/%u base48=%d/%u requested_missing=%u applied_views=%u override_calls=%u missing_glyphs=%u last_missing_cp=%04x skipped_nonbmp=%u diag_session=%llu diag_generation=%llu diag_events=%u diag_suppressed=%u error=%s",initialized,disabled,active,used,bases[A5_FONT_BASE_20].available,current[A5_FONT_BASE_20]?current[A5_FONT_BASE_20]->char_count:0,bases[A5_FONT_BASE_38].available,current[A5_FONT_BASE_38]?current[A5_FONT_BASE_38]->char_count:0,bases[A5_FONT_BASE_48].available,current[A5_FONT_BASE_48]?current[A5_FONT_BASE_48]->char_count:0,requested_missing,applied_views,override_calls,last_missing_glyphs,last_missing_cp,skipped_nonbmp,(unsigned long long)diagnostic_session,(unsigned long long)diagnostic_generation,diagnostic_events,diagnostic_suppressed,last_error);
    return n>=0&&(uint32_t)n<cap?0:-1;
}
