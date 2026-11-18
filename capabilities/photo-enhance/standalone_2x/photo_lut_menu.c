#include <stdlib.h>
#include <string.h>
#include "photo_lut_menu.h"
enum { MAGIC=0x434c4153U, VMT_BYTES=0x110 };
static A5PhotoLutMenuApi api; static A5PhotoLutPageDescriptor desc; static void *page,*left_model,*right_model,*switch_model,*left_ints,*left_strings,*right_ints,*right_strings,*switch_ints,*switch_strings;
static int suppress_switch,lists_attached=1;
static uint32_t get_l(void *o){(void)o;return desc.get_left(desc.context);}
static uint32_t get_r(void *o){(void)o;return desc.get_right(desc.context);}
static void set_l(void *o,uint32_t i){(void)o;if(i<desc.left_count&&api.can_write("MENU_LUT"))desc.set_left(desc.context,i);}
static void set_r(void *o,uint32_t i){(void)o;if(i<desc.right_count&&api.can_write("MENU_STRENGTH"))desc.set_right(desc.context,i);}
static void *str_l(void *o){(void)o;uint32_t i=get_l(0);return api.new_string(desc.left[i<desc.left_count?i:0]);}
static void *str_r(void *o){(void)o;uint32_t i=get_r(0);return api.new_string(desc.right[i<desc.right_count?i:0]);}
static uint32_t get_s(void *o){(void)o;return desc.get_enabled(desc.context)?1:0;}
static void set_s(void *o,uint32_t i){(void)o;if(i<2&&api.can_write("MENU_ENABLE")){desc.set_enabled(desc.context,i);a5_photo_lut_menu_prepare();}}
static void *str_s(void *o){(void)o;return api.new_string(get_s(0)?"ON":"OFF");}
static void switch_mode_changed(void *sw){
 if(!sw||suppress_switch)return;
 uint8_t enabled=*((uint8_t*)sw+0xb15)?1:0;
 if(api.can_write("MENU_ENABLE"))desc.set_enabled(desc.context,enabled);
 a5_photo_lut_menu_prepare();
}
static void unlock_all(void){
 if(!api.unlock_object)return; void *x[]={page,left_model,right_model,switch_model,left_ints,left_strings,right_ints,right_strings,switch_ints,switch_strings};
 for(unsigned i=0;i<sizeof(x)/sizeof(x[0]);i++)if(x[i])api.unlock_object(x[i]);
 page=left_model=right_model=switch_model=left_ints=left_strings=right_ints=right_strings=switch_ints=switch_strings=0;
}
static int fill(int kind,void *iv,void *sv){
 uint32_t count=kind==1?desc.right_count:(kind==2?2:desc.left_count);
 if(count<1||count>api.capacity)return 0;
 api.set_int_len(iv,count);api.set_str_len(sv,count);
 for(uint32_t i=0;i<count;i++){
  const char *s=kind==2?(i?"ON":"OFF"):(kind==1?desc.right[i]:desc.left[i]);
  if(!s)return 0; api.set_int(iv,i,i);api.set_string(sv,i,api.new_string(s));
 }
 return 1;
}
static int model(int kind,void **out,void **ints_out,void **strings_out){
 void *m=api.new_object(api.enum_class,0),*iv=api.new_object(api.int_class,0),*sv=api.new_object(api.str_class,0); if(!m||!iv||!sv)return 0;
 uintptr_t *native=api.enum_class;if((uint32_t)native[0]!=MAGIC||native[2]!=(uintptr_t)api.enum_parent||(uint32_t)native[4]!=0xb0)return 0;
 if(!fill(kind,iv,sv))return 0;
 api.set_int_vessel(m,iv);api.set_str_vessel(m,sv);void *v=malloc(VMT_BYTES);if(!v)return 0;memcpy(v,native,VMT_BYTES);uintptr_t *q=v;
 /* SimpleSwitch_onSelectChanged dispatches GetValue at +0x58, not
  * GetCurOptionIdx at +0x70.  Only the self-owned ON/OFF model maps that
  * value directly to enabled; LUT style/strength models keep native slots. */
 if(kind==2)q[0x58/8]=(uintptr_t)get_s;
 q[0x70/8]=(uintptr_t)(kind==2?get_s:(kind?get_r:get_l));q[0x78/8]=(uintptr_t)(kind==2?set_s:(kind?set_r:set_l));q[0xd0/8]=(uintptr_t)(kind==2?str_s:(kind?str_r:str_l));
 /* All observed Universal/Enum virtual calls load dispatch from [model]
  * (for example GetCurOptionIdx -> ldr x8,[x0]).  +0x18 is left at the
  * native class identity established by EwNewObjectIndirect for GC/casts. */
 *(void**)m=v;
 api.lock_object(m);api.lock_object(iv);api.lock_object(sv);
 *out=m;*ints_out=iv;*strings_out=sv;return 1;
}
int a5_photo_lut_menu_init(const A5PhotoLutMenuApi *a,const A5PhotoLutPageDescriptor *d){
 if(page)return a5_photo_lut_menu_update(d);if(!a||!d||d->left_count<1||d->right_count<1||d->left_count>a->capacity||d->right_count>a->capacity||!d->get_left||!d->get_right||!d->get_enabled||!d->set_left||!d->set_right||!d->set_enabled||!a->can_write)return 0;api=*a;desc=*d;
 if(!api.new_object||!api.new_string||!api.lock_object||!api.unlock_object||!api.set_int_vessel||!api.set_str_vessel||!api.set_int_len||!api.set_str_len||!api.set_int||!api.set_string||!api.bind_left||!api.bind_right||!api.bind_switch||!api.group_visible||!api.group_enabled||!api.group_add||!api.group_remove||!api.set_left_caption||!api.set_right_caption||!api.set_switch_mode||!api.set_mode_slot||!api.new_slot||!api.enum_class||!api.enum_parent||!api.int_class||!api.str_class||!api.page_class||api.capacity<2)return 0;
 if(!model(0,&left_model,&left_ints,&left_strings)||!model(1,&right_model,&right_ints,&right_strings)||!model(2,&switch_model,&switch_ints,&switch_strings)){unlock_all();return 0;}
 page=api.new_object(api.page_class,0);if(!page){unlock_all();return 0;}api.lock_object(page);
 if(!a5_photo_lut_menu_prepare()){unlock_all();return 0;}return 1;
}
int a5_photo_lut_menu_update(const A5PhotoLutPageDescriptor *d){
 if(!page||!d||d->left_count<1||d->right_count<1||d->left_count>api.capacity||d->right_count>api.capacity||!d->left||!d->right)return 0;
 /* A List OnSetLen may redraw synchronously.  Detach both vessels first;
  * they remain rooted by our locks and prepare() rebinds on this GUI thread.
  * The caller promises this happens only while the page is closed. */
 api.bind_left(page,0);api.bind_right(page,0);
 /* The menu owns neither labels nor the descriptor.  The GUI's catalog row
  * snapshot remains alive until the next closed-page refill. */
 desc=*d;
 return fill(0,left_ints,left_strings)&&fill(1,right_ints,right_strings)&&fill(2,switch_ints,switch_strings);
}
int a5_photo_lut_menu_prepare(void){if(!page||!left_model||!right_model||!switch_model)return 0;void *left=(char*)page+0x6f8,*right=(char*)page+0xe38;/* Same-pointer binds return early; NULL->self forces native SmartList OnListUpdate and rereads current value. */api.bind_left(page,0);api.bind_right(page,0);api.bind_left(page,left_model);api.bind_right(page,right_model);api.bind_switch(page,switch_model);void *sw=(char*)page+0x24c0;*(uint32_t*)((char*)sw+0xb10)=0;api.set_left_caption(sw,api.new_string("ON"));api.set_right_caption(sw,api.new_string("OFF"));A5EwSlot slot=api.new_slot(sw,switch_mode_changed);api.set_mode_slot(sw,slot);uint8_t on=desc.get_enabled(desc.context)?1:0;suppress_switch=1;api.set_switch_mode(sw,on);suppress_switch=0;if(on&&!lists_attached){api.group_add(page,left,0);api.group_add(page,right,0);lists_attached=1;}api.group_visible(left,on);api.group_enabled(left,on);api.group_visible(right,on);api.group_enabled(right,on);if(!on&&lists_attached){api.group_remove(page,left);api.group_remove(page,right);lists_attached=0;}api.group_visible((char*)page+0x1578,0);api.group_enabled((char*)page+0x1578,0);api.group_visible((char*)page+0x1a00,0);api.group_enabled((char*)page+0x1a00,0);return 1;}
void *a5_photo_lut_menu_page(void){return page;}
