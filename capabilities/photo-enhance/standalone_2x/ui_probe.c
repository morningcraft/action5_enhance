#define _GNU_SOURCE
#include "ui_probe.h"
#include "runtime.h"
#include "../video_lut/video_runtime.h"
#include "lut_menu_font.h"
#include <dlfcn.h>
#include <errno.h>
#include <stddef.h>
#include <sys/file.h>
#include <sys/uio.h>
#include <stdio.h>
#include <string.h>
typedef struct {uint64_t a,b;} Rect;
static int readself(const void *src,void *dst,size_t n){struct iovec a={dst,n},b={(void*)src,n};return src&&process_vm_readv(getpid(),&a,1,&b,1,0)==(ssize_t)n;}
static void *pointer(void *o,unsigned off){void *p=0;if(o)readself((char*)o+off,&p,8);return p;}
static uint32_t word(void *o,unsigned off){uint32_t v=0;readself((char*)o+off,&v,sizeof(v));return v;}
static void *get_auto(void *(*fn)(void*,void*),const char *descriptor,const char *klass){void *a=dlsym(RTLD_DEFAULT,descriptor),*b=dlsym(RTLD_DEFAULT,klass);return fn&&a&&b?fn(a,b):NULL;}
static void json_text(FILE *f,void *text){
 uint16_t chars[64]={0};if(!text||!readself(text,chars,sizeof(chars))){fputs("null",f);return;}
 fputc('"',f);for(unsigned i=0;i<64&&chars[i];i++){unsigned c=chars[i];if(c=='"'||c=='\\')fprintf(f,"\\%c",c);else if(c>=32&&c<127)fputc(c,f);else fprintf(f,"\\u%04x",c);}fputc('"',f);
}
static void view(FILE *f,const char *name,void *o,int touch){
 static Rect(*bounds)(void*);static uint32_t(*visible)(void*),(*enabled)(void*),(*tenabled)(void*);
 if(!bounds){bounds=dlsym(RTLD_DEFAULT,"CoreRectView_OnGetBounds");visible=dlsym(RTLD_DEFAULT,"CoreGroup_OnGetVisible");enabled=dlsym(RTLD_DEFAULT,"CoreGroup_OnGetEnabled");tenabled=dlsym(RTLD_DEFAULT,"CoreSimpleTouchHandler_OnGetEnabled");}
 fprintf(f,"\"%s\":",name);if(!o){fputs("null",f);return;}
 void *type=pointer(o,0x18);Dl_info info={0};dladdr(type,&info);Rect r={0,0};if(bounds&&!touch)r=bounds(o);
 fprintf(f,"{\"object\":\"%p\",\"class\":\"%s\",\"owner\":\"%p\",\"bounds\":[%d,%d,%d,%d],\"visible\":%d,\"enabled\":%d}",o,info.dli_sname?info.dli_sname:"unknown",pointer(o,0x30),(int32_t)r.a,(int32_t)(r.a>>32),(int32_t)r.b,(int32_t)(r.b>>32),!touch&&visible?(int)visible(o):-1,touch?(tenabled?(int)tenabled(o):-1):(enabled?(int)enabled(o):-1));
}
static void model(FILE *f,const char *name,void *o,int value){
 fprintf(f,"\"%s\":",name);if(!o){fputs("null",f);return;}void **v=pointer(o,0);unsigned(*num)(void*)=(void*)v[0x68/8],(*index)(void*)=(void*)v[0x70/8],(*getvalue)(void*)=(void*)v[0x58/8];
 unsigned count=num?num(o):0;void *(*getstring)(void*,unsigned)=(void*)v[0x80/8];
 fprintf(f,"{\"object\":\"%p\",\"count\":%u,\"index\":%u,\"value\":%d,\"option_strings\":[",o,count,index?index(o):0,value&&getvalue?(int)getvalue(o):-1);
 for(unsigned i=0;i<count&&i<100;i++){if(i)fputc(',',f);json_text(f,getstring?getstring(o,i):NULL);}fputs("]}",f);
}
static void smart_list(FILE *f,const char *name,void *o){
 fprintf(f,"\"%s\":",name);if(!o){fputs("null",f);return;}
 /* These are renderer-state fields, not a claim that pixels are currently
  * visible.  OnSetEnumOption stores its current selected index at +0x724. */
 fprintf(f,"{\"object\":\"%p\",\"enum_option\":\"%p\",\"selected_index\":%u,\"range_start\":%u,\"range_limit\":%u}",o,pointer(o,0xa8),word(o,0x724),word(o,0x720),word(o,0x72c));
}
static void root_draw(FILE *f,void *root){
 void *vmt=pointer(root,0),*draw=pointer(vmt,0x68);Dl_info d={0};dladdr(draw,&d);
 fprintf(f,"\"root_draw\":{\"vmt\":\"%p\",\"fn\":\"%p\",\"module\":\"%s\"}",vmt,draw,d.dli_fname?d.dli_fname:"unknown");
}
static void panel_items(FILE *f,void *panel){
 fprintf(f,"\"panel_items\":");if(!panel){fputs("null",f);return;}
 uint32_t count=word(panel,0x2468);if(count>16)count=16;
 fprintf(f,"{\"count\":%u,\"items\":[",count);
 for(unsigned i=0;i<16;i++){if(i)fputc(',',f);void *item=pointer((char*)panel+0x1f0+i*8,0);if(!item){fputs("null",f);continue;}static Rect(*bounds)(void*);static uint32_t(*embedded)(void*);if(!bounds){bounds=dlsym(RTLD_DEFAULT,"CoreRectView_OnGetBounds");embedded=dlsym(RTLD_DEFAULT,"CoreGroup_OnGetEmbedded");}Rect r={0,0};if(bounds)r=bounds(item);fprintf(f,"{\"object\":\"%p\",\"bounds\":[%d,%d,%d,%d],\"embedded\":%d}",item,(int32_t)r.a,(int32_t)(r.a>>32),(int32_t)r.b,(int32_t)(r.b>>32),embedded?(int)embedded(item):-1);}
 fputs("]}",f);
}
static void panel_scroll(FILE *f,void *panel){
 fprintf(f,"\"panel_scroll\":");if(!panel){fputs("null",f);return;}
 void *handler=(char*)panel+0x8f0,*type=pointer(handler,0x18);Dl_info info={0};dladdr(type,&info);uint64_t value=0;readself((char*)panel+0xb40,&value,sizeof(value));
 fprintf(f,"{\"handler\":\"%p\",\"class\":\"%s\",\"slide_value_raw\":\"0x%llx\"}",handler,info.dli_sname?info.dli_sname:"unknown",(unsigned long long)value);
}
int a5_ui_probe(const A5UIProbe *s,const char *path){
 if(!s||!path||strncmp(path,A5_RUN "/",sizeof(A5_RUN)))return -1;
 char part[256];snprintf(part,sizeof(part),"%s.part",path);FILE *f=fopen(part,"w");if(!f)return -2;
 int video=a5_video_mode();A5LutSetting selected=video?a5_video_selected():a5_lut_selected(),active=video?a5_video_active():a5_lut_active();unsigned profile=video?a5_video_profile():0,last=video?a5_video_last_style():a5_lut_last_style();int supported=video?a5_video_supported():a5_lut_supported();
 fprintf(f,"{\"pid\":%ld,\"mono_ns\":%llu,\"source\":\"%s\",\"profile\":%u,\"selected\":[%u,%u],\"active\":[%u,%u],\"last_style\":%u,\"supported\":%d,\"capture_busy\":%d,",(long)getpid(),(unsigned long long)a5_clock_ns(),video?"video":"photo",profile,selected.id,selected.strength,active.id,active.strength,last,supported,s->capture_busy);
 void *(*auto_object)(void*,void*)=dlsym(RTLD_DEFAULT,"EwGetAutoObject");
 unsigned(*photo)(void*)=dlsym(RTLD_DEFAULT,"ArchwayCamera_IsPhotoMode");
 fprintf(f,"\"gui_is_photo\":%d,",s->camera&&photo?(int)photo(s->camera):-1);
 char font_status[512];if(!a5_lut_menu_font_status(font_status,sizeof(font_status)))fprintf(f,"\"lut_font_status\":\"%s\",",font_status);
 void *(*hud_get)(void)=dlsym(RTLD_DEFAULT,"a5_photo_lut_hud_view");
 void *hud=hud_get?hud_get():NULL;view(f,"lut_hud",hud,0);
 fputs(",\"lut_hud_text\":",f);json_text(f,pointer(hud,0x88));fputc(',',f);
 int (*guide_state)(void)=dlsym(RTLD_DEFAULT,"a5_gui_zoom_guide_state");
 unsigned long(*guide_suppressed)(void)=dlsym(RTLD_DEFAULT,"a5_gui_zoom_guide_suppressed");
 fprintf(f,"\"zoom_guide\":%d,\"zoom_guide_suppressed\":%lu,",guide_state?guide_state():-1,guide_suppressed?guide_suppressed():0);
 if(auto_object){
  void *pages=get_auto(auto_object,"ArchwaygPages","__vmt_ArchwayPages");
  void *position=get_auto(auto_object,"DeviceLiveviewgPosition","__vmt_DeviceLiveviewPosition");
  void *size=get_auto(auto_object,"DeviceLiveviewgSize","__vmt_DeviceLiveviewSize");
  uint64_t src[2]={0},dst[2]={0};unsigned rotation=0,ori=0,win[2]={0};
  if(pages){readself((char*)pages+0x12f8,src,16);readself((char*)pages+0x1328,dst,16);readself((char*)pages+0x136c,&rotation,4);}
  if(position){readself((char*)position+0x38,&ori,4);readself((char*)position+0x28,win,8);}
  (void)size;
  fprintf(f,"\"layout\":{\"pages\":\"%p\",\"source\":[%d,%d,%d,%d],\"derived\":[%d,%d,%d,%d],\"rotation\":%u,\"device_orientation\":%u,\"device_size\":[%u,%u]},",pages,(int32_t)src[0],(int32_t)(src[0]>>32),(int32_t)src[1],(int32_t)(src[1]>>32),(int32_t)dst[0],(int32_t)(dst[0]>>32),(int32_t)dst[1],(int32_t)(dst[1]>>32),rotation,ori,win[0],win[1]);
 }
 fputs("\"probe_scope\":\"object-state-only; not compositor-pixel proof\",",f);view(f,"root",s->root,0);fputc(',',f);root_draw(f,s->root);fputc(',',f);view(f,"liveview",s->liveview,0);fputc(',',f);view(f,"panel",s->panel,0);fputc(',',f);panel_items(f,s->panel);fputc(',',f);panel_scroll(f,s->panel);fputc(',',f);view(f,"entry",s->entry,0);fputc(',',f);view(f,"page",s->page,0);
 void *layer=s->menu_layer,*app=layer?pointer(layer,0x188):NULL,*current=layer?pointer(layer,0xb8):NULL;
 void *live_layer=app?pointer(app,0x4b0):NULL;
 fprintf(f,",\"native_menu\":{\"layer\":\"%p\",\"app\":\"%p\",\"current_page\":\"%p\",\"count\":%d,\"dialog_count\":%d,\"liveview_layer\":\"%p\",\"liveview_owner\":\"%p\",\"liveview_attached\":%s,\"lut_is_current\":%s}",layer,app,current,app?(int32_t)word(app,0x4c8c):-1,app?(int32_t)word(app,0x4c88):-1,live_layer,pointer(live_layer,0x30),app&&live_layer&&pointer(live_layer,0x30)==app?"true":"false",current&&current==s->page?"true":"false");
 fprintf(f,",\"return_parent\":{\"object\":\"%p\",\"owner\":\"%p\",\"active\":%s,\"baseline_count\":%d}",s->return_parent,pointer(s->return_parent,0x30),s->return_parent_active?"true":"false",s->return_parent_count);
 if(s->entry){fputc(',',f);view(f,"entry_touch",(char*)s->entry+0x1038,1);}
 if(s->page){void *p=s->page,*sw=(char*)p+0x24c0;fputc(',',f);view(f,"left",(char*)p+0x6f8,0);fputc(',',f);view(f,"right",(char*)p+0xe38,0);fputc(',',f);view(f,"status_left",(char*)p+0x1578,0);fputc(',',f);view(f,"status_right",(char*)p+0x1a00,0);fputc(',',f);view(f,"switch",sw,0);
  fputc(',',f);model(f,"left_model",pointer(p,0x6d0),0);fputc(',',f);model(f,"right_model",pointer(p,0x6d8),0);fputc(',',f);model(f,"switch_model",pointer(p,0x6e0),1);fputc(',',f);smart_list(f,"left_render_state",(char*)p+0x6f8);fputc(',',f);smart_list(f,"right_render_state",(char*)p+0xe38);
  unsigned char mode=0;int left=0;readself((char*)sw+0xb15,&mode,1);readself((char*)sw+0xb10,&left,4);
  fprintf(f,",\"switch_mode\":%u,\"switch_left_value\":%d,\"caption_left\":",mode,left);json_text(f,pointer(sw,0xae8));fputs(",\"caption_right\":",f);json_text(f,pointer(sw,0xae0));
  void *slot_obj=pointer(sw,0xb0),*slot_fn=pointer(sw,0xb8);Dl_info d={0};dladdr(slot_fn,&d);fprintf(f,",\"switch_callback\":{\"receiver\":\"%p\",\"fn\":\"%p\",\"module\":\"%s\"}",slot_obj,slot_fn,d.dli_fname?d.dli_fname:"unknown");
 }
 fputs("}\n",f);int failed=ferror(f);if(fclose(f))failed=1;if(failed||rename(part,path))return -3;return 0;
}

/* This transport is independent of the older UI diagnostic actions. Readers
 * are the two whitelisted GUI threads. The request owner publishes with rename,
 * and removes the request and responses while holding the exclusive lock. */
#define A5_SCENE_REQUEST A5_RUN "/ui-scene.request"
enum { SCENE_TOKENS=256, SCENE_ROWS=16, SCENE_UNITS=64, SCENE_CACHE_LIMIT=1024 };
static const uint64_t scene_max_ttl_ns=10000000000ULL;

static int scene_read_request(int fd,A5UISceneRequest *request) {
    static const char magic[]="A5_UI_SCENE1 ";
    char line[80];
    ssize_t n=pread(fd,line,sizeof(line),0);
    const size_t start=sizeof(magic)-1;
    const size_t time_start=start+33;
    if(n<(ssize_t)(time_start+2)||n>=(ssize_t)sizeof(line)||
       memcmp(line,magic,start)||line[start+32]!=' '||line[n-1]!='\n')return 0;
    for(size_t i=start;i<start+32;i++)
        if((line[i]<'0'||line[i]>'9')&&(line[i]<'a'||line[i]>'f'))return 0;
    uint64_t deadline=0;
    for(size_t i=time_start;i<(size_t)n-1;i++){
        if(line[i]<'0'||line[i]>'9')return 0;
        unsigned digit=(unsigned)(line[i]-'0');
        if(deadline>(UINT64_MAX-digit)/10)return 0;
        deadline=deadline*10+digit;
    }
    uint64_t now=a5_clock_ns();
    if(deadline<=now||deadline-now>scene_max_ttl_ns)return 0;
    memcpy(request->token,line+start,32);
    request->token[32]=0;
    request->deadline_ns=deadline;
    return 1;
}

int a5_ui_scene_request(A5UISceneRequest *request,uint64_t deadline_ns) {
    static A5UISceneRequest seen[SCENE_TOKENS];
    static unsigned next;
    int fd=open(A5_SCENE_REQUEST,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0)return 0;
    struct stat st;
    int ok=fstat(fd,&st)==0&&S_ISREG(st.st_mode)&&scene_read_request(fd,request);
    close(fd);
    /* A previous notification may race the publication of the next file.
     * Leave that next token untouched until its own notification arrives. */
    if(!ok||request->deadline_ns!=deadline_ns)return 0;
    uint64_t now=a5_clock_ns();
    for(unsigned i=0;i<SCENE_TOKENS;i++)
        if(seen[i].deadline_ns>now&&!strcmp(seen[i].token,request->token))return 0;
    seen[next]=*request;
    next=(next+1)%SCENE_TOKENS;
    return 1;
}

typedef struct { int32_t left,top,right,bottom; } SceneRect;

static int scene_read(const void *object,size_t offset,void *out,size_t size) {
    return object&&readself((const char*)object+offset,out,size);
}

static int scene_exact(void *object,void *klass) {
    return klass&&pointer(object,0x18)==klass;
}

static int scene_visible(void *object) {
    unsigned char flags=0;
    /* CoreGroup and ViewsText stock OnGetVisible both read this bit. */
    return scene_read(object,0x40,&flags,1)&&(flags&1);
}

static const char *scene_bool(int value) {
    return value<0?"null":(value?"true":"false");
}

static void scene_rect(FILE *f,const SceneRect *rect) {
    if(!rect){fputs("null",f);return;}
    fprintf(f,"[%d,%d,%d,%d]",rect->left,rect->top,rect->right,rect->bottom);
}

static void scene_rect_field(FILE *f,void *object,unsigned offset) {
    SceneRect rect;
    scene_rect(f,scene_read(object,offset,&rect,sizeof(rect))?&rect:NULL);
}

static void scene_uint_field(FILE *f,void *object,unsigned offset) {
    uint32_t value;
    if(scene_read(object,offset,&value,sizeof(value)))fprintf(f,"%u",value);
    else fputs("null",f);
}

static void scene_optional_int(FILE *f,int value) {
    if(value>=0)fprintf(f,"%d",value);
    else fputs("null",f);
}

static void scene_layout(FILE *f,const A5UIScene *s) {
    void *pages=scene_exact(s->pages,s->pages_class)?s->pages:NULL;
    void *position=scene_exact(s->position,s->position_class)?s->position:NULL;
    void *live_layer=pointer(s->app,0x4b0);
    int attached=live_layer&&pointer(live_layer,0x30)==s->app;
    void *liveview=attached&&pointer(s->liveview,0x30)==live_layer?s->liveview:NULL;
    fputs(",\"layout\":{\"source\":",f);
    scene_rect_field(f,pages,0x12f8);
    fputs(",\"derived\":",f);
    scene_rect_field(f,pages,0x1328);
    fputs(",\"rotation\":",f);
    scene_uint_field(f,pages,0x136c);
    fputs(",\"device_orientation\":",f);
    scene_uint_field(f,position,0x38);
    uint32_t size[2];
    fputs(",\"device_size\":",f);
    if(scene_read(position,0x28,size,sizeof(size)))fprintf(f,"[%u,%u]",size[0],size[1]);
    else fputs("null",f);
    fputs(",\"liveview_canvas_bounds\":",f);
    scene_rect_field(f,liveview,0x50);
    fputs(",\"photo_aspect\":",f);
    scene_optional_int(f,s->photo_aspect);
    fputs(",\"photo_zoom\":",f);
    scene_optional_int(f,s->photo_zoom);
    fputs(",\"last_extension_refresh_monotonic_ns\":",f);
    if(s->last_layout_refresh_ns)fprintf(f,"%llu",(unsigned long long)s->last_layout_refresh_ns);
    else fputs("null",f);
    void *page=pointer(s->menu_layer,0xb8);
    uint32_t menu_count=0;
    int has_count=scene_read(s->app,0x4c8c,&menu_count,sizeof(menu_count));
    const char *current=!s->menu_layer?"unknown":page?(page==s->lut_page?"lut":"native_menu"):
                         (menu_count?"parameter_menu":(attached?"liveview":"unknown"));
    fprintf(f,"},\"native_menu\":{\"current_page\":\"%s\",\"menu_count\":",current);
    if(has_count)fprintf(f,"%u",menu_count);else fputs("null",f);
    fputs(",\"dialog_count\":",f);
    scene_uint_field(f,s->app,0x4c88);
    fprintf(f,",\"usb_dialog\":%s,\"liveview_attached\":%s}",
            scene_bool(s->usb_dialog),scene_bool(s->app?attached:-1));
}

static void scene_grid_image(FILE *f,const A5UIScene *s,void *grid,void *owner,
                             unsigned offset,int parent_visible) {
    void *image=(char*)grid+offset;
    if(!scene_exact(image,s->grid_image_class)||pointer(image,0x30)!=owner){
        fputs("null",f);
        return;
    }
    fputs("{\"bounds\":",f);
    scene_rect_field(f,image,0x50);
    fprintf(f,",\"visible\":%s}",scene_bool(parent_visible&&(word(image,0x94)&0x100)));
}

static void scene_grid(FILE *f,const A5UIScene *s) {
    /* GridPage is an embedded field on both exact stock apps. The observed
     * raw Grid rectangle and the rendered images' local rectangles differ. */
    void *grid=s->app?(char*)s->app+0x960:NULL;
    if(!scene_exact(grid,s->grid_class)||pointer(grid,0x30)!=s->app){
        fputs(",\"grid\":null",f);
        return;
    }
    fputs(",\"grid\":{\"native_rect\":",f);
    scene_rect_field(f,grid,0x240);
    fputs(",\"bounds\":",f);
    scene_rect_field(f,grid,0x50);
    int shown=scene_visible(grid);
    fprintf(f,",\"visible\":%s,\"landscape_image\":",scene_bool(shown));
    scene_grid_image(f,s,grid,grid,0x3b8,shown);
    void *portrait=(char*)grid+0xa30;
    fputs(",\"portrait_parent_bounds\":",f);
    portrait=pointer(portrait,0x30)==grid?portrait:NULL;
    scene_rect_field(f,portrait,0x50);
    fputs(",\"portrait_image\":",f);
    if(portrait)scene_grid_image(f,s,grid,portrait,0xde8,shown&&scene_visible(portrait));
    else fputs("null",f);
    fputc('}',f);
}

typedef struct {
    uint16_t chars[SCENE_UNITS];
    unsigned units;
    int complete,redacted;
} SceneString;

typedef struct {
    SceneString raw,processed;
    void *handle;
    unsigned font_size;
    uint32_t codepoints[SCENE_UNITS];
    unsigned codes;
    unsigned char cached[SCENE_UNITS]; /* 0 unobserved, 1 ink area, 2 zero area */
    int known,bound,match;
} SceneText;

typedef struct {
    SceneRect bounds;
    unsigned column;
    SceneText text[2];
} SceneRow;

static SceneString scene_string(void *string) {
    SceneString result={0};
    if(!string)return result;
    int whole=readself(string,result.chars,sizeof(result.chars));
    for(unsigned i=0;i<SCENE_UNITS;i++){
        if(!whole&&!scene_read(string,i*2,&result.chars[i],2))break;
        result.units=i;
        if(!result.chars[i]){result.complete=1;break;}
        result.units=i+1;
    }
    /* Custom CUBE titles can be user supplied. Keep filesystem paths out of
     * device exports even if a title embeds one in the middle of a label. */
    for(unsigned i=0;i<result.units;i++){
        uint16_t prev=i?result.chars[i-1]:' ';
        if(result.chars[i]=='\\'||(result.chars[i]=='/'&&
           (i<2||prev<=32||prev==':'||prev=='('||prev=='['||prev=='=')))
            result.redacted=1;
    }
    return result;
}

static void scene_json_string(FILE *f,const SceneString *text) {
    if(!text->complete||text->redacted){fputs("null",f);return;}
    fputc('"',f);
    for(unsigned i=0;i<text->units;i++){
        unsigned c=text->chars[i];
        if(c=='"'||c=='\\')fprintf(f,"\\%c",c);
        else if(c>=32&&c<127)fputc(c,f);
        else if(c>=0xd800&&c<=0xdbff){
            if(i+1<text->units&&text->chars[i+1]>=0xdc00&&text->chars[i+1]<=0xdfff){
                fprintf(f,"\\u%04x\\u%04x",c,text->chars[i+1]);
                i++;
            }else fputs("\\ufffd",f);
        }else if(c>=0xdc00&&c<=0xdfff)fputs("\\ufffd",f);
        else fprintf(f,"\\u%04x",c);
    }
    fputc('"',f);
}

static void scene_read_text(SceneText *text,const A5UIScene *s,void *group,unsigned offset) {
    void *view=(char*)group+offset;
    if(!scene_exact(view,s->auto_text_class)||pointer(view,0x30)!=group)return;
    text->known=1;
    text->font_size=word(view,0x320);
    text->raw=scene_string(pointer(view,0x88));
    text->processed=scene_string(pointer(view,0x80));
    if(text->raw.redacted||text->processed.redacted)
        text->raw.redacted=text->processed.redacted=1;
    void *font=pointer(view,0x68);
    void *font_class=dlsym(RTLD_DEFAULT,"__vmt_ResourcesFont");
    void *expected=a5_lut_menu_font_get(text->font_size);
    text->bound=font!=NULL;
    text->match=expected?font==expected:-1;
    if(scene_exact(font,font_class))text->handle=pointer(pointer(font,0x28),0x10);
    if(!text->raw.complete||text->raw.redacted)return;
    for(unsigned i=0;i<text->raw.units;i++){
        uint32_t cp=text->raw.chars[i];
        if(cp>=0xd800&&cp<=0xdbff&&i+1<text->raw.units){
            uint32_t low=text->raw.chars[i+1];
            if(low>=0xdc00&&low<=0xdfff){
                cp=0x10000+(cp-0xd800)*1024+low-0xdc00;
                i++;
            }
        }
        if(cp<=0x20||cp==0x7f||cp==0x3000||cp==0xfeff)continue;
        unsigned j=0;
        while(j<text->codes&&text->codepoints[j]!=cp)j++;
        if(j==text->codes)text->codepoints[text->codes++]=cp;
    }
}

static int scene_bounded_rect(const SceneRect *r) {
    return r->left>=-8192&&r->top>=-8192&&r->right<=8192&&r->bottom<=8192&&
           r->left<r->right&&r->top<r->bottom;
}

typedef struct {
    SceneRow rows[SCENE_ROWS];
    unsigned used;
    int limited;
} SceneRows;

static SceneRect scene_shift(SceneRect r,int x,int y) {
    return (SceneRect){r.left+x,r.top+y,r.right+x,r.bottom+y};
}

static int scene_overlaps(SceneRect a,SceneRect b) {
    return a.left<b.right&&a.right>b.left&&a.top<b.bottom&&a.bottom>b.top;
}

/* Both native SmartLists embed a CoreVerticalList at +0xc0. Enumerate its
 * owned row instances as the legacy tree walk does. The row's text source at
 * +0xa8 is deliberately hidden by the OEM: the visible +0x870 ViewsWarpGroup
 * draws it instead. Its verified +0x100 Group field must point back to the
 * pair of text views' owner. Use item geometry, which the warp uses to place
 * the text, and clip it against the live scroll viewport. */
static void scene_list_rows(const A5UIScene *s,SceneRows *rows,void *list,unsigned column) {
    void *list_class=dlsym(RTLD_DEFAULT,"__vmt_CoreVerticalList");
    void *item_class=dlsym(RTLD_DEFAULT,"__vmt_ImageSettingSimpleItem");
    void *warp_class=dlsym(RTLD_DEFAULT,"__vmt_ViewsWarpGroup");
    void *vertical=(char*)list+0xc0;
    if(!scene_exact(vertical,list_class)||pointer(vertical,0x30)!=list||
       !scene_visible(list)||!scene_visible(vertical))return;
    SceneRect list_rect,vertical_rect;
    if(!scene_read(list,0x50,&list_rect,sizeof(list_rect))||!scene_bounded_rect(&list_rect)||
       !scene_read(vertical,0x50,&vertical_rect,sizeof(vertical_rect))||!scene_bounded_rect(&vertical_rect))return;
    vertical_rect=scene_shift(vertical_rect,list_rect.left,list_rect.top);
    void *item=pointer(vertical,0x68);
    for(unsigned seen=0;item;seen++){
        if(seen==64||rows->used==SCENE_ROWS){rows->limited=1;break;}
        if(pointer(item,0x30)!=vertical)break;
        void *next=pointer(item,0x28);
        if(scene_exact(item,item_class)&&scene_visible(item)){
            void *warp=(char*)item+0x870,*group=(char*)item+0xa8;
            SceneRect rect;
            if(scene_exact(warp,warp_class)&&pointer(warp,0x30)==item&&scene_visible(warp)&&
               scene_exact(group,s->shadow_text_class)&&pointer(group,0x30)==item&&
               pointer(warp,0x100)==group&&scene_read(item,0x50,&rect,sizeof(rect))&&scene_bounded_rect(&rect)){
                rect=scene_shift(rect,vertical_rect.left,vertical_rect.top);
                if(scene_overlaps(rect,vertical_rect)&&scene_overlaps(rect,list_rect)){
                    SceneRow *row=&rows->rows[rows->used];
                    row->bounds=rect;
                    row->column=column;
                    /* The foreground is +0x3f8, the offset shadow is +0xb8. */
                    scene_read_text(&row->text[0],s,group,0x3f8);
                    scene_read_text(&row->text[1],s,group,0xb8);
                    if(row->text[0].known||row->text[1].known)rows->used++;
                }
            }
        }
        item=next;
    }
}

static void scene_read_glyph_cache(SceneRows *rows,unsigned *scanned,int *limited) {
    if(!rows->used)return;
    void *head=dlsym(RTLD_DEFAULT,"EwGlyphCacheHead");
    void *node=pointer(head,0);
    /* Prior read-only TTFE evidence: head is linked newest to older via +8,
     * font handle +0x28, character +0x30, width/height +0x38/+0x3a. */
    struct {
        void *next,*prev;
        unsigned char other[0x18];
        void *handle;
        uint32_t cp;
        int16_t atlas_x,atlas_y,width,height;
    } entry;
    _Static_assert(offsetof(__typeof__(entry),width)==0x38,"glyph cache ABI");
    while(node&&*scanned<SCENE_CACHE_LIMIT&&readself(node,&entry,sizeof(entry))){
        ++*scanned;
        for(unsigned r=0;r<rows->used;r++)for(unsigned t=0;t<2;t++){
            SceneText *text=&rows->rows[r].text[t];
            if(!text->handle||text->handle!=entry.handle)continue;
            for(unsigned i=0;i<text->codes;i++)
                if(!text->cached[i]&&text->codepoints[i]==entry.cp)
                    text->cached[i]=(entry.width>0&&entry.height>0)?1:2;
        }
        node=entry.prev;
    }
    *limited=node!=NULL;
}

static void scene_text_json(FILE *f,const SceneText *text) {
    if(!text->known){fputs("null",f);return;}
    fprintf(f,"{\"font_size\":%u,\"font_bound\":%s,\"font_matches_expected\":%s,\"text\":",
            text->font_size,scene_bool(text->bound),scene_bool(text->match));
    scene_json_string(f,&text->raw);
    fputs(",\"processed\":",f);
    scene_json_string(f,&text->processed);
    int same=-1;
    const SceneString *raw=&text->raw,*processed=&text->processed;
    if(raw->complete&&processed->complete&&!raw->redacted&&!processed->redacted&&
       processed->units>=2&&processed->chars[0]==1&&processed->chars[1]==processed->units-1)
        same=raw->units==processed->units-2&&!memcmp(raw->chars,processed->chars+2,raw->units*2);
    fprintf(f,",\"text_complete\":%s,\"processed_complete\":%s,\"text_redacted\":%s,\"content_matches_processed\":%s",
            scene_bool(raw->complete),scene_bool(processed->complete),scene_bool(raw->redacted),scene_bool(same));
    unsigned ink=0,unknown=0,zero=0;
    fputs(",\"cached_zero_area_codepoints\":[",f);
    for(unsigned i=0;i<text->codes;i++){
        if(text->cached[i]==2)fprintf(f,"%s%u",zero++?",":"",text->codepoints[i]);
        else if(text->cached[i]==1)ink++;
        else unknown++;
    }
    fprintf(f,"],\"cached_ink_codepoints\":%u,\"unobserved_codepoints\":%u}",ink,unknown);
}

static void scene_fonts(FILE *f,const A5UIScene *s) {
    SceneRows rows={0};
    if(s->lut_page){
        const unsigned offsets[]={0x6f8,0xe38};
        for(unsigned i=0;i<2;i++){
            void *list=(char*)s->lut_page+offsets[i];
            if(pointer(list,0x30)==s->lut_page)scene_list_rows(s,&rows,list,i);
        }
    }
    unsigned glyphs=0;
    int glyph_limit=0;
    scene_read_glyph_cache(&rows,&glyphs,&glyph_limit);
    unsigned initialized=0,disabled=0,active=0,versions=0,missing=0,views=0,overrides=0;
    unsigned base_avail[3],extra_chars[3];
    char status[512];
    int has_status=!a5_lut_menu_font_status(status,sizeof(status))&&
        sscanf(status,"initialized=%u disabled=%u active=%u versions=%u base20=%u/%u base38=%u/%u base48=%u/%u requested_missing=%u applied_views=%u override_calls=%u",
               &initialized,&disabled,&active,&versions,&base_avail[0],&extra_chars[0],
               &base_avail[1],&extra_chars[1],&base_avail[2],&extra_chars[2],&missing,&views,&overrides)==13;
    fprintf(f,",\"font_summary\":{\"lut_current\":%s,\"visible_rows\":%u,\"row_scan_limited\":%s,\"cached_entries_read\":%u,\"glyph_scan_incomplete\":%s",
            scene_bool(s->lut_page!=NULL),rows.used,scene_bool(rows.limited),glyphs,scene_bool(glyph_limit));
    if(has_status)
        fprintf(f,",\"initialized\":%s,\"disabled\":%s,\"active\":%s,\"versions\":%u,\"requested_missing\":%u,\"override_calls\":%u",
                scene_bool(initialized),scene_bool(disabled),scene_bool(active),versions,missing,overrides);
    fputs("},\"lut_rows\":[",f);
    for(unsigned i=0;i<rows.used;i++){
        const SceneRow *r=&rows.rows[i];
        fprintf(f,"%s{\"column\":\"%s\",\"bounds\":",i?",":"",r->column?"strength":"name");
        scene_rect(f,&r->bounds);
        fputs(",\"primary\":",f);
        scene_text_json(f,&r->text[0]);
        fputs(",\"shadow\":",f);
        scene_text_json(f,&r->text[1]);
        fputc('}',f);
    }
    fputc(']',f);
}

static uint64_t scene_start_ticks(void) {
    char line[1024];
    FILE *f=fopen("/proc/self/stat","r");
    if(!f)return 0;
    char *got=fgets(line,sizeof(line),f);
    fclose(f);
    /* Field 2 is parenthesized and can contain whitespace and ')'. */
    char *field=got?strrchr(line,')'):NULL;
    if(!field)return 0;
    char *last=NULL;
    field=strtok_r(field+1," ",&last);
    for(unsigned i=3;i<22&&field;i++)field=strtok_r(NULL," ",&last);
    if(!field)return 0;
    char *end;
    errno=0;
    unsigned long long ticks=strtoull(field,&end,10);
    return !errno&&*field&&!*end?(uint64_t)ticks:0;
}

static int scene_same_request(int fd,const A5UISceneRequest *request) {
    struct stat open_stat,live_stat;
    A5UISceneRequest current;
    return fstat(fd,&open_stat)==0&&S_ISREG(open_stat.st_mode)&&
           lstat(A5_SCENE_REQUEST,&live_stat)==0&&
           open_stat.st_dev==live_stat.st_dev&&open_stat.st_ino==live_stat.st_ino&&
           scene_read_request(fd,&current)&&current.deadline_ns==request->deadline_ns&&
           !strcmp(current.token,request->token);
}

static void scene_write_response(const A5UISceneRequest *request,unsigned display,
                                 const char *data,size_t length) {
    char final[sizeof(A5_RUN)+56],tmp[sizeof(A5_RUN)+60];
    snprintf(final,sizeof(final),A5_RUN "/ui-scene-%s-%u.json",request->token,display);
    snprintf(tmp,sizeof(tmp),"%s.tmp",final);
    int request_fd=open(A5_SCENE_REQUEST,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if(request_fd<0)return;
    if(flock(request_fd,LOCK_SH|LOCK_NB)==0&&scene_same_request(request_fd,request)){
        int fd=open(tmp,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600);
        if(fd>=0){
            ssize_t written=write(fd,data,length);
            int closed=close(fd);
            if(written!=(ssize_t)length||closed||!scene_same_request(request_fd,request)||
               rename(tmp,final)!=0)unlink(tmp);
        }
    }
    close(request_fd);
}

void a5_ui_scene_publish(const A5UISceneRequest *request,unsigned display,const A5UIScene *scene) {
    uint64_t observed=a5_clock_ns();
    if(display>1||observed>=request->deadline_ns)return;
    uint64_t start=scene_start_ticks();
    if(!start)return;
    char *body=NULL;
    size_t length=0;
    FILE *f=open_memstream(&body,&length);
    if(!f)return;
    fprintf(f,"{\"schema\":\"a5-ui-scene-screen/v1\",\"token\":\"%s\",\"display\":%u,\"monotonic_ns\":%llu,\"pid\":%ld,\"start_ticks\":%llu,\"state\":\"%s\"",
            request->token,display,(unsigned long long)observed,(long)getpid(),
            (unsigned long long)start,scene->power_allowed?"observed":"power_gated");
    if(scene->power_allowed){
        scene_layout(f,scene);
        scene_grid(f,scene);
        scene_fonts(f,scene);
    }
    fputs("}\n",f);
    int failed=ferror(f);
    if(fclose(f))failed=1;
    /* Acquire the request lease only after the UI evidence has been copied.
     * Holding it through the atomic rename prevents cleanup races. */
    if(!failed&&length<=64*1024)scene_write_response(request,display,body,length);
    free(body);
}
