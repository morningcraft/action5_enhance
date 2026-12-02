/* Wayland protocol observation/crop on camera-owned video surfaces only.
 * No Gst topology, sensor, destination rectangle, or GUI process changes. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdarg.h>
#include "runtime.h"
struct wl_interface {const char *name;int version,method_count;void *methods;int event_count;void *events;};
union wl_argument {int32_t i;uint32_t u;int32_t f;const char *s;void *o;uint32_t n;void *a;int32_t h;};
typedef void *(*Marshal)(void*,uint32_t,const struct wl_interface*,uint32_t,uint32_t,union wl_argument*);
typedef struct {void *viewport,*surface;int32_t src[4],dst[2];int source_known,applied,commits;} View;
static View views[24];
static pthread_mutex_t view_lock=PTHREAD_MUTEX_INITIALIZER;
static void *wl_symbol(const char *name) {
 void *s=dlsym(RTLD_NEXT,name);if(s)return s;
 /* Gst plugins load their Wayland dependency with RTLD_LOCAL. RTLD_NEXT
  * from a preload then cannot see it; resolve the already loaded SONAME. */
 static void *h;
 if(!h)h=dlopen("libwayland-client.so.0",RTLD_NOW|RTLD_NOLOAD);
 return h?dlsym(h,name):NULL;
}
int a5_wayland_resolver_selftest(void) {
 void *h=dlopen("libwayland-client.so.0",RTLD_NOW|RTLD_LOCAL);
 if(!h)return 1;
 return !(wl_symbol("wl_proxy_marshal_array_flags")&&wl_symbol("wl_proxy_get_class")&&wl_symbol("wl_proxy_get_version"));
}
static void pvlog(const char *fmt,...) {
 FILE *f=fopen(A5_RUN "/preview.log","a");if(!f)return;
 fprintf(f,"%llu ",(unsigned long long)a5_clock_ns());
 va_list a;va_start(a,fmt);vfprintf(f,fmt,a);va_end(a);fputc('\n',f);fclose(f);
}
static void apply_source(View *v,Marshal real,uint32_t (*verof)(void*)) {
 if(!v->source_known||!verof)return;
 int32_t w=v->src[2],h=v->src[3];
 if(w<=256*100||h<=256*100)return;
 /* Only the photo source families can use the legacy viewport crop.
  * Video and non-photo surfaces never consult the photo zoom setting. */
 int photo_source=w==h||(int64_t)w*3==(int64_t)h*4||(int64_t)w*4==(int64_t)h*3;
 /* The owned 640x480 sample already represents the 2x source rectangle.
  * Use the native viewport's current size so the transition tracks caps. */
 if(v->src[0]==0&&v->src[1]==0&&w==640*256&&h==480*256&&a5_photo_detail_enabled())
  photo_source=0;
 int zoom=photo_source&&access(A5_RUN "/preview-enabled",F_OK)==0?a5_zoom():1;
 if((zoom==2)==v->applied)return;
 union wl_argument a[4];for(int k=0;k<4;k++)a[k].f=v->src[k];
 if(zoom==2){a[0].f+=a[2].f/4;a[1].f+=a[3].f/4;a[2].f/=2;a[3].f/=2;}
 real(v->viewport,1,NULL,verof(v->viewport),0,a);v->applied=zoom==2;
 pvlog("APPLY surface=%p viewport=%p zoom=%d fixed=%d,%d,%d,%d",v->surface,v->viewport,zoom,a[0].f,a[1].f,a[2].f,a[3].f);
}
void *wl_proxy_marshal_array_flags(void *proxy,uint32_t op,const struct wl_interface *iface,uint32_t version,uint32_t flags,union wl_argument *args) {
 Marshal real=wl_symbol("wl_proxy_marshal_array_flags");
 const char *(*classof)(void*)=wl_symbol("wl_proxy_get_class");
 uint32_t (*verof)(void*)=wl_symbol("wl_proxy_get_version");
 if(!real)return NULL;
 if(!classof)return real(proxy,op,iface,version,flags,args);
 const char *cls=classof(proxy);if(!cls)return real(proxy,op,iface,version,flags,args);
 if(iface&&iface->name&&!strcmp(iface->name,"wp_viewport")&&!strcmp(cls,"wp_viewporter")&&op==1) {
  void *created=real(proxy,op,iface,version,flags,args);
  if(created&&args){pthread_mutex_lock(&view_lock);for(unsigned i=0;i<24;i++)if(!views[i].viewport){views[i]=(View){.viewport=created,.surface=args[1].o};pvlog("VIEWPORT new=%p surface=%p",created,args[1].o);break;}pthread_mutex_unlock(&view_lock);}
  return created;
 }
 pthread_mutex_lock(&view_lock);
 for(unsigned i=0;i<24;i++) {
  View *v=&views[i];if(!v->viewport)continue;
  if(proxy==v->viewport&&!strcmp(cls,"wp_viewport")) {
   if(op==1&&args){for(int k=0;k<4;k++)v->src[k]=args[k].f;v->source_known=1;v->applied=0;pvlog("SOURCE viewport=%p fixed=%d,%d,%d,%d",proxy,v->src[0],v->src[1],v->src[2],v->src[3]);}
   if(op==2&&args){v->dst[0]=args[0].i;v->dst[1]=args[1].i;pvlog("DEST viewport=%p size=%dx%d",proxy,v->dst[0],v->dst[1]);}
   if(op==0){pvlog("DESTROY viewport=%p",proxy);memset(v,0,sizeof(*v));}
   /* The next stock commit applies the correct source if needed. */
   void *result=real(proxy,op,iface,version,flags,args);
   pthread_mutex_unlock(&view_lock);return result;
  }
  if(proxy==v->surface&&!strcmp(cls,"wl_surface")&&op==6) {
   if(v->commits++<3)pvlog("COMMIT surface=%p viewport=%p src=%d,%d,%d,%d dst=%dx%d",proxy,v->viewport,v->src[0],v->src[1],v->src[2],v->src[3],v->dst[0],v->dst[1]);
   /* Apply before this existing commit; stock display owns flushing. */
   apply_source(v,real,verof);
   break;
  }
 }
 pthread_mutex_unlock(&view_lock);
 return real(proxy,op,iface,version,flags,args);
}
