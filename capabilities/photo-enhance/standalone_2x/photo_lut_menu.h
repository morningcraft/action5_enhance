#ifndef A5_PHOTO_LUT_MENU_H
#define A5_PHOTO_LUT_MENU_H
#include <stdint.h>
typedef void *(*A5NewObjectFn)(void*,void*);
typedef void *(*A5NewStringFn)(const char*);
typedef void (*A5SetVesselFn)(void*,void*);
typedef void (*A5SetLenFn)(void*,uint32_t);
typedef void (*A5SetIntFn)(void*,uint32_t,int32_t);
typedef void (*A5SetStringFn)(void*,uint32_t,void*);
typedef void (*A5BindOptionFn)(void*,void*);
typedef void (*A5ObjectLockFn)(void*);
typedef struct { void *a,*b; } A5EwSlot;
typedef A5EwSlot (*A5NewSlotFn)(void*,void(*)(void*));
typedef struct {
 A5NewObjectFn new_object; A5NewStringFn new_string; A5SetVesselFn set_int_vessel,set_str_vessel;
 A5SetLenFn set_int_len,set_str_len; A5SetIntFn set_int; A5SetStringFn set_string;
 A5BindOptionFn bind_left,bind_right,bind_switch; A5ObjectLockFn lock_object,unlock_object;
 void (*group_visible)(void*,uint8_t),(*group_enabled)(void*,uint8_t);
 void (*group_add)(void*,void*,int),(*group_remove)(void*,void*);
 void (*set_left_caption)(void*,void*),(*set_right_caption)(void*,void*),(*set_switch_mode)(void*,uint8_t),(*set_mode_slot)(void*,A5EwSlot); A5NewSlotFn new_slot;
 /* The matched Int/String vessel pair determines capacity.  This is 100 for
  * the catalog page (and may still be 20 for a future small page). */
 void *enum_class,*enum_parent,*int_class,*str_class,*page_class;
 uint32_t capacity;
 int (*can_write)(const char*);
} A5PhotoLutMenuApi;
/* Generic page descriptor: photo supplies only persistent get/set callbacks;
 * future video LUT can instantiate the same native controls with another adapter. */
typedef struct { const char *title,*const* left,*const* right; uint32_t left_count,right_count;
 uint32_t (*get_left)(void*),(*get_right)(void*),(*get_enabled)(void*); void (*set_left)(void*,uint32_t),(*set_right)(void*,uint32_t),(*set_enabled)(void*,uint32_t); void *context; } A5PhotoLutPageDescriptor;
int a5_photo_lut_menu_init(const A5PhotoLutMenuApi*,const A5PhotoLutPageDescriptor*);
/* Refill the anchored native vessels.  GUI-thread only, and only while this
 * page is not shown; callers own all descriptor text for the next open. */
int a5_photo_lut_menu_update(const A5PhotoLutPageDescriptor*);
/* Call on the GUI thread immediately before ShowMenu.  It rebinds self-owned
 * models in case UniversalListPage_BeforeRemove cleared its model fields. */
int a5_photo_lut_menu_prepare(void);
void *a5_photo_lut_menu_page(void);
#endif
