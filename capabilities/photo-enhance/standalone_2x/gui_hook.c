/*
 * A5 standalone 2x -- main-display GUI integration.
 *
 * This is an LD_PRELOAD interposer for the exact 10.00.16.13 disp0 binary.
 * It leaves every stock slot and signal intact.  The only extra object is a
 * CoreSimpleTouchHandler anchored below the existing zoom-ratio icon.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#include "runtime.h"
#include "../video_lut/video_runtime.h"
#include "photo_lut_menu.h"
#include "ui_probe.h"
#include "ew_ui_capture.h"
#include "lut_menu_font.h"
#include "lut_font_request_scope.h"
#include "power_trace.h"
#include "gui_power_policy.h"
#include "gui_startup_layout.h"

/* These are callback-identification RVAs only.  Every callable framework
 * address and the class descriptor below is resolved from this process's own
 * dynsym, so disp0 addresses are never applied to disp1. */
typedef struct { const char *sha256, *md5; uintptr_t show_rva, update_rva,auto_a,auto_b,zoom_guide_flag; } GuiProfile;
static const GuiProfile gui_profiles[] = {
    {"30eb933b1c2315984e150885124d277c13c1cef3194ba6c08cb3d4d1f6656db1","e4b00fbbb5fb9d71e1b5bfb1dc887647",0x8da740UL,0x8d2910UL,0x393b0f0,0x393c448,0x1dea4},
    {NULL,"0cbdb94f9e22b57a959181a0d9bd4050",0x8ab630UL,0x8a3810UL,0x33cd368,0x33ce630,0x1deb4},
};

typedef struct { void *a, *b; } Slot;
typedef Slot (*EwNewSlotFn)(void *object, void (*callback)(void *));
typedef void (*EwSignalFn)(Slot slot, void *sender);
typedef void (*VoidObjectFn)(void *object);
typedef void *(*NewObjectFn)(void *class_descriptor, void *unused);
typedef void *(*LoadResourceFn)(void *descriptor,void *resource_class);
typedef void *(*NewStringFn)(const char *ascii);
/* Reversed from dji_gui_on_disp0 PLT call sites: x0=UTF-8 bytes, w1=byte
 * length; it is not ABI-compatible with EwNewStringAnsi(const char *). */
typedef void *(*NewStringUtf8Fn)(const char *utf8,uint32_t bytes);
typedef void (*VisibleFn)(void *object, uint8_t visible);
typedef void (*TextFn)(void *text, void *xstring);
typedef Slot (*BoundsFn)(void *object); /* x0/x1: two packed int32 points */
/* CoreRectView_OnSetBounds takes its 16-byte rect in x1/x2.  This is verified
 * from both whitelisted GUI binaries: it moves x1/x2 into the rect update
 * path after x0 is retained as self. */
typedef void (*SetBoundsFn)(void *object, uint64_t top_left, uint64_t bottom_right);
typedef void (*PointFn)(void *object, uint64_t point);
typedef void (*EnabledFn)(void *object, uint8_t enabled);
typedef void (*GroupAddFn)(void *parent, void *child, int order);
typedef uint32_t (*CaptureInProgressFn)(void *camera);
typedef uint32_t (*ArchwaySystemStateFn)(void *system);

static EwNewSlotFn real_new_slot;
static EwSignalFn real_signal;
static VoidObjectFn lock_object, unlock_object;
static NewObjectFn new_object;
static LoadResourceFn real_load_resource;
static NewStringFn new_string;
static NewStringUtf8Fn new_string_utf8;
static VisibleFn group_visible, frame_visible;
static uint32_t (*group_get_visible)(void*);
static VoidObjectFn stock_factory_text, stock_debug_page;
static VisibleFn factory_text_set_visible;
static int show_engineering_ui;
static uint64_t engineering_ui_next_check;
static int startup_layout_power_interrupted;
static void *startup_layout_app, *native_front_app_class, *native_dialog_class, *native_usb_frame_class;
static void *scene_pages, *scene_position, *scene_position_class;
static uint64_t scene_last_layout_refresh_ns;
typedef struct {
    uint32_t pending[2];
    uint64_t deadline_ns;
} A5UISceneNotify;
_Static_assert(sizeof(A5UISceneNotify)==16&&offsetof(A5UISceneNotify,deadline_ns)==8,
               "C5 scene notification layout");
static A5UISceneNotify *scene_notify;
static TextFn set_string;
static BoundsFn get_bounds;
static SetBoundsFn set_bounds;
/* Same-binary CoreGroup__InvalidateArea virtual dispatcher: x0=self,
 * x1/x2=packed XRect; the native root owns actual clearing/redrawing. */
static SetBoundsFn invalidate_area;
static PointFn point1, point2, point3, point4;
static EnabledFn set_enabled;
static GroupAddFn group_add;
static void (*group_remove)(void*,void*);
static uint32_t (*group_get_embedded)(void*);
static int (*quad_rect)(void*);
static int (*quad_inside)(void*,uint64_t);
static void *(*get_root)(void*);
static int (*drive_hit)(void*,uint32_t,uint32_t,uint64_t);
/* Same-binary export: CoreRoot_DriveCursorMovement@0x6962b0, 28B wrapper.
 * Embedded Wizard's CoreRoot contract is bool DriveCursorMovement(point). */
static int (*drive_move)(void*,uint64_t);
static void *lock_layer_class;
static uint32_t (*lock_state)(void*);
static void (*unlock_screen)(void*);
static void *gui_base, *touch_handler_class, *menu_shadow_text_class, *core_group_class;
static void *osmo_gui_app_class,*dji_slide_touch_handler_class;
static void *enum_option_class, *enum_option_parent_class, *int_option_list100_class, *str_option_list100_class, *universal_list_page_class;
static void *dynamic_text_btn_class, *menu_layer_class, *image_setting_panel_class;
static void (*show_menu)(void*,void*);
static void (*stock_show_buttons)(void*);
static void (*panel_hide)(void*),(*panel_show)(void*);
static void (*advanced_format)(void*,void*);
static void (*stock_entry_update)(void*,uint32_t);
static uintptr_t entry_dispatch[64];
static void *captured_panel;
static int menu_native_ready;
static void (*dynamic_release)(void*);
static A5SetVesselFn menu_set_int_vessel, menu_set_str_vessel;
static A5SetLenFn menu_set_int_len, menu_set_str_len;
static A5SetIntFn menu_set_int; static A5SetStringFn menu_set_string;
static A5BindOptionFn menu_bind_left, menu_bind_right;
static A5BindOptionFn menu_bind_switch;
static VisibleFn group_enabled;
static void (*switch_left_caption)(void*,void*),(*switch_right_caption)(void*,void*);
static void (*switch_mode)(void*,uint8_t),(*switch_slot)(void*,A5EwSlot);
static void *camera_object;
static void *(*get_auto_object)(void*,void*);
static void (*set_dzoom_support)(void*,uint32_t);
static void (*update_dzoom_support)(void*);
static CaptureInProgressFn get_capture_in_progress;
static ArchwaySystemStateFn get_device_enable, is_device_running;
static void *archway_system_class, *archway_system_object;
static void *power_sys_mode_class, *power_sys_mode_object;
static ArchwaySystemStateFn get_power_level_pre, get_power_level_processing, get_power_level_done;
static int trace_last_device_enable=-1, trace_last_device_running=-1;
static int trace_last_power_pre=-1, trace_last_power_processing=-1, trace_last_power_done=-1;
static uint64_t trace_icon_action_ns,trace_hud_action_ns,trace_install_action_ns;
static A5GuiPowerPolicy gui_power_policy;
static int gui_power_refresh_pending;
static VoidObjectFn stock_user_guide_update;
static void (*set_zoom_panel_guide)(void*,uint8_t);
static uint32_t (*native_is_photo)(void*);
static int photo_ui_active, aspect_ui_active;
static unsigned long zoom_guide_suppressed;
static void (*real_notify)(void*,uint32_t);
static int support_forced;
static const GuiProfile *active_profile;
static void *owned_page, *candidate_page, *owned_icon, *candidate_icon, *owned_handler;
static void *owned_lut_name, *owned_lut_strength;
/* Photo-only name and tap target. The HUD font is attached directly. */
static void *owned_lut_hud, *owned_lut_hud_shadow, *hud_text_class;
static void *owned_lut_hud_handler;
static TextFn hud_string,hud_font;
static VisibleFn hud_visible;
static void (*hud_color)(void*,uint32_t),(*hud_alignment)(void*,uint32_t),(*hud_wrap)(void*,uint8_t);
static void (*hud_ellipsis)(void*,uint8_t);
static SetBoundsFn hud_bounds;
static Slot hud_touch_bounds;
static void *aspect_mode_class, *aspect_app;
static void *aspect_model, *aspect_stock_model, *aspect_metadata_descriptor, *aspect_metadata_class;
static VoidObjectFn aspect_stock_mode_status, aspect_update_middle;
static void (*aspect_bind_model)(void*,void*);
static uint32_t (*aspect_is_normal_photo)(void*);
static uintptr_t *aspect_original_dispatch;
static uintptr_t aspect_dispatch[0xe0/sizeof(uintptr_t)];
static A5PhotoCrop aspect_pending;
static uint64_t aspect_deadline;
static uint64_t aspect_next_refresh;
static void *aspect_grid_class, *aspect_grid, *grid_pages_descriptor, *grid_pages_class, *grid_pages;
static void *grid_image_class, *cam_mode_class;
static SetBoundsFn grid_image_set_bounds;
static struct { Slot stock,applied; int active; } grid_images[2];
static TextFn cam_mode_text_setters[3];
static VoidObjectFn stock_photo_caption;
static void *(*new_string_wide)(const uint16_t*);
static void *last_cropped_caption;
static void *debug_model_class, *debug_model, *advanced_descriptor, *advanced_class;
static VoidObjectFn stock_debug_observer;
static uint32_t (*debug_get_flag)(void*);
static int debug_synced;
static uint64_t debug_sync_due, debug_sync_end;
static A5PhotoCrop last_aspect=A5_PHOTO_FULL;
static char hud_last_name[96];
static uint64_t hud_font_generation;
static unsigned hud_last_id;
static int hud_last_w,hud_last_h,hud_shown;
static void *owned_lut_name_handler, *owned_lut_strength_handler;
static void (*stock_icon_update)(void *);
static pthread_t ui_thread;
static int ui_thread_known, gui_ready;
static unsigned lut_font_build_depth;
static unsigned font_resource_returns;
static void *lut_auto_text_class,*lut_font_refresh_body;
static unsigned long font_owner_scope_hits;
static int init_attempted;
static uint64_t last_refresh_ns;
static int last_eligible=-1,last_zoom=-1;
static Slot last_bounds;
static Slot last_lut_name_bounds, last_lut_strength_bounds;
static int lut_ui_available;
/* These are GUI-owned, immutable for an open page.  Do not put the 200KiB
 * A5CatalogSnapshot on the GUI callback stack. */
static A5CatalogSnapshot catalog_snapshot;
static char catalog_names[100][96];
static const char *catalog_labels[100];
static uint32_t catalog_ids[100], catalog_count;
static uint64_t catalog_generation, catalog_scan_token, catalog_scan_deadline;
static int catalog_scan_pending, catalog_scan_timed_out;
static void *catalog_scan_entry;
/* The one native UniversalListPage is shared, but its backing settings are
 * not.  Capture this at open time and require it to still match before every
 * callback: switching photo/video or video color profile can never redirect
 * a stale page write into the other setting file. */
enum { A5_LUT_MENU_NONE=0, A5_LUT_MENU_PHOTO=1, A5_LUT_MENU_VIDEO=2 };
typedef struct { unsigned source,profile; } A5LutMenuContext;
static A5LutMenuContext open_lut_context;
static __thread int in_hook;
static __thread unsigned signal_depth;
static __thread int creating_lut_entry;
static void *lut_entry;
static void *lut_entry_panel;
static void *lut_menu_layer;
static void *lut_menu_page;
static unsigned lut_redraw_remaining;
static uint64_t lut_redraw_at;
static void *catalog_scan_layer;
static void *catalog_scan_parent_page;
static void *lut_return_parent,*lut_return_panel,*lut_return_layer;
static int32_t lut_return_menu_count=-1;
static Slot catalog_scan_panel_bounds;
/* Evidence: same 10.00.16.13 ShowButtons uses a 16-pointer panel vector
 * (+0x1f0..+0x268); product_ui/panel-readonly.json observed six originals.
 * Count is runtime truth; a NULL word alone is never treated as capacity. */
enum { PANEL_ITEM_CAPACITY=16 };
static uint32_t lut_entry_index,lut_entry_original_count;
static void *lut_scroll_panel;
static uint64_t lut_scroll_old_min,lut_scroll_written_min;
static int lut_scroll_extended;
static void install_page(void);
static void process_ui_test(void);
static void process_ui_observe(void);
static void process_ui_scene(uint64_t now, int power_allowed);
static void install_lut_menu_entry(void);
static int ensure_lut_menu(const A5LutMenuContext *context);
static void poll_catalog_scan(void);
static void catalog_entry_state(void);
static void gui_log(const char *format, ...);
static void lut_entry_label(void *entry);
static uint64_t now_ns(void);
static int on_ui_thread(void);
static int menu_parent_is_active(void *parent,void *layer);
static void refresh_ui(int force);
static int write_zoom_atomically(int zoom);

static int gui_photo_mode(void) {
    return camera_object&&native_is_photo&&native_is_photo(camera_object);
}

static int gui_photo_zoom(void) {
    return a5_photo_feature(A5_FEATURE_ZOOM)&&gui_photo_mode()&&a5_eligible();
}

/* The native status getters below were disassembled from both whitelisted
 * display executables before use.  They read byte state from their supplied
 * existing object and return; no getter is used until that object's class was
 * observed in a real EwNewSlot registration. */
typedef struct { int enable,running,pre,processing,done; } GuiPowerTraceState;
static GuiPowerTraceState gui_trace_snapshot(void) {
    GuiPowerTraceState state;
    state.enable=archway_system_object&&get_device_enable?(int)get_device_enable(archway_system_object):-1;
    state.running=archway_system_object&&is_device_running?(int)is_device_running(archway_system_object):-1;
    state.pre=power_sys_mode_object&&get_power_level_pre?(int)get_power_level_pre(power_sys_mode_object):-1;
    state.processing=power_sys_mode_object&&get_power_level_processing?(int)get_power_level_processing(power_sys_mode_object):-1;
    state.done=power_sys_mode_object&&get_power_level_done?(int)get_power_level_done(power_sys_mode_object):-1;
    return state;
}
static int gui_trace_status_changed(const char *reason) {
    GuiPowerTraceState state=gui_trace_snapshot();
    int old_enable=trace_last_device_enable,old_running=trace_last_device_running;
    int old_pre=trace_last_power_pre,old_processing=trace_last_power_processing,old_done=trace_last_power_done;
    int changed=state.enable!=old_enable||state.running!=old_running||
        state.pre!=old_pre||state.processing!=old_processing||state.done!=old_done;
    if(!changed)return 0;
    trace_last_device_enable=state.enable;trace_last_device_running=state.running;
    trace_last_power_pre=state.pre;trace_last_power_processing=state.processing;trace_last_power_done=state.done;
    int display_id=active_profile==&gui_profiles[0]?0:(active_profile==&gui_profiles[1]?1:-1);
    a5_power_trace_emit("native_state_change",reason,"state_changed",display_id,
        -1,-1,state.enable,state.running,state.pre,state.processing,state.done,old_enable,
        old_running,old_pre,old_processing,old_done);
    return 1;
}
/* Each mutation category has independent sampling.  In particular, a quiet
 * EwSignal can never consume the only diagnostic record for an immediately
 * following HUD/icon action. */
static void gui_trace_action(const char *reason,const char *action,uint64_t *last_at,int force) {
    uint64_t now=now_ns();
    if(!force&&now-*last_at<250000000ULL)return;
    *last_at=now;
    GuiPowerTraceState state=gui_trace_snapshot();
    int display_id=active_profile==&gui_profiles[0]?0:(active_profile==&gui_profiles[1]?1:-1);
    a5_power_trace_emit("gui_mutation",reason,action,display_id,-1,-1,state.enable,state.running,
        state.pre,state.processing,state.done,trace_last_device_enable,trace_last_device_running,
        trace_last_power_pre,trace_last_power_processing,trace_last_power_done);
}
/* Do not infer running state from a signal, display resume, USB, or touch.
 * The OEM getters are the only admission condition for work owned by this
 * preload.  Stock calls are deliberately made before callers consult this. */
static int gui_power_allows_pure(void) {
    GuiPowerTraceState trace=gui_trace_snapshot();
    return a5_gui_power_allows((A5GuiPowerState){trace.enable,trace.running});
}
static int gui_power_allows(const char *reason) {
    /* camera_set_zoom_control can originate outside the GUI thread.  Keep
     * that path read-only: no policy transition, trace counter, or UI cache
     * is shared with it. */
    if(!on_ui_thread())return gui_power_allows_pure();
    GuiPowerTraceState trace=gui_trace_snapshot();
    A5GuiPowerState state={trace.enable,trace.running};
    A5GuiPowerTransition transition=a5_gui_power_update(&gui_power_policy,state);
    int display_id=active_profile==&gui_profiles[0]?0:(active_profile==&gui_profiles[1]?1:-1);
    if(transition!=A5_GUI_POWER_STEADY) {
        a5_power_trace_emit("gui_power_gate",reason,
            transition==A5_GUI_POWER_BECAME_ALLOWED?"allowed":"blocked",display_id,
            -1,-1,state.device_enable,state.device_running,trace.pre,trace.processing,trace.done,
            trace_last_device_enable,trace_last_device_running,trace_last_power_pre,
            trace_last_power_processing,trace_last_power_done);
        gui_log("GUI_POWER_GATE transition=%s reason=%s enable=%d running=%d suppressed=%lu",
                transition==A5_GUI_POWER_BECAME_ALLOWED?"allowed":"blocked",reason,
                state.device_enable,state.device_running,gui_power_policy.suppressed);
        if(transition==A5_GUI_POWER_BECAME_ALLOWED)gui_power_refresh_pending=1;
        else startup_layout_power_interrupted=1;
    }
    if(gui_power_policy.allowed) return 1;
    unsigned long count=a5_gui_power_note_suppressed(&gui_power_policy);
    /* Powers of two provide bounded diagnostics throughout a long sleep. */
    if((count&(count-1UL))==0) {
        a5_power_trace_emit("gui_power_gate",reason,"suppressed",display_id,
            -1,-1,state.device_enable,state.device_running,trace.pre,trace.processing,trace.done,
            trace_last_device_enable,trace_last_device_running,trace_last_power_pre,
            trace_last_power_processing,trace_last_power_done);
        gui_log("GUI_POWER_GATE_SUPPRESSED reason=%s count=%lu enable=%d running=%d",
                reason,count,state.device_enable,state.device_running);
    }
    return 0;
}
static int gui_power_recovered(void) {
    int pending=gui_power_refresh_pending;
    gui_power_refresh_pending=0;
    return pending;
}
int a5_gui_zoom_guide_state(void) {
    return owned_page&&active_profile?*(uint8_t*)((char*)owned_page+active_profile->zoom_guide_flag):-1;
}
unsigned long a5_gui_zoom_guide_suppressed(void) { return zoom_guide_suppressed; }
static void own_user_guide_update(void *page) {
    if(!stock_user_guide_update)return;
    /* Keep the OEM updater for every other guide and mode. The native setter
     * is idempotent: clearing a true flag queues at most one extra update. */
    if(gui_ready&&on_ui_thread()&&page==owned_page&&owned_handler&&set_zoom_panel_guide&&
       native_is_photo&&camera_object&&native_is_photo(camera_object)&&a5_eligible()&&
       gui_power_allows("user_guide_clear")) {
        int was=a5_gui_zoom_guide_state();
        set_zoom_panel_guide(page,0);
        if(was){zoom_guide_suppressed++;gui_log("ZOOM_GUIDE_SUPPRESS page=%p count=%lu",page,zoom_guide_suppressed);}
    }
    stock_user_guide_update(page);
}

static void *find_menu_layer(void *object) {
    for(unsigned i=0;i<7&&object;i++) {
        if(*(void**)object==menu_layer_class)return object;
        object=*(void**)((char*)object+0x30);
    }
    return NULL;
}

static int panel_effectively_visible(void *panel) {
    if(!panel||!get_root||!group_get_visible)return 0;
    void *root=get_root(panel);if(!root)return 0;
    void *child=NULL;int current_menu=0;
    for(unsigned i=0;i<16&&panel;i++) {
        if(!group_get_visible(panel))return 0;
        /* Native transitions leave old settings pages attached and Visible
         * for a while.  Their panels must not replace the active entry just
         * because an old page creates a slot during its animation/update. */
        if(*(void**)panel==menu_layer_class) {
            if(!child||!menu_parent_is_active(child,panel))return 0;
            current_menu=1;
        }
        if(panel==root)return current_menu;
        child=panel;
        panel=*(void**)((char*)panel+0x30);
    }
    return 0;
}

static int lut_page_is_current(void) {
    if(!lut_menu_layer||!lut_menu_page||!menu_layer_class||!group_get_visible)return 0;
    return *(void**)lut_menu_layer==menu_layer_class &&
           *(void**)((char*)lut_menu_layer+0xb8)==lut_menu_page &&
           *(void**)((char*)lut_menu_page+0x30)==lut_menu_layer &&
           group_get_visible(lut_menu_page);
}
static int lut_font_scope(void) {
    return lut_font_build_depth||lut_page_is_current();
}
/* Native child Backward clears MenuLayer.SubPage, then invokes ReturnSlot to
 * reveal the existing parameter panel.  That live parent still owns one menu
 * count; NULL SubPage alone does not mean every menu has closed. */
static int menu_parent_is_active(void *parent,void *layer) {
    if(!parent||!layer)return 0;
    void *current=*(void**)((char*)layer+0xb8);
    if(current==parent)return 1;
    if(current||parent!=lut_return_parent||layer!=lut_return_layer||!lut_return_panel||
       *(void**)((char*)parent+0x30)!=layer||!group_get_visible(lut_return_panel))return 0;
    void *app=*(void**)((char*)layer+0x188);
    return app&&lut_return_menu_count>=0&&
           *(int32_t*)((char*)app+0x4c8c)==lut_return_menu_count&&
           *(int32_t*)((char*)app+0x4c88)==0;
}
/* Exact whitelisted GUI ABI: both native apps keep their MenuLayer at
 * app+0x4b8; layer+0x188 points back to that same app/counter owner. */
static void *current_menu_layer(void) {
    if(lut_menu_layer&&*(void**)lut_menu_layer==menu_layer_class)return lut_menu_layer;
    void *layer=find_menu_layer(captured_panel);
    if(layer)return layer;
    void *root=owned_page&&get_root?get_root(owned_page):NULL;
    if(!root)root=aspect_app;
    if(!root)return NULL;
    layer=*(void**)((char*)root+0x4b8);
    return layer&&*(void**)layer==menu_layer_class&&*(void**)((char*)layer+0x188)==root?layer:NULL;
}
static void *menu_parent_page(void *object,void *layer) {
    for(unsigned i=0;i<8&&object;i++) {
        void *owner=*(void**)((char*)object+0x30);
        if(owner==layer)return object;
        object=owner;
    }
    return NULL;
}
static void remember_parameter_parent(void *panel,void *layer) {
    void *parent=menu_parent_page(panel,layer),*app=layer?*(void**)((char*)layer+0x188):NULL;
    if(!parent||!app)return;
    int changed=parent!=lut_return_parent||layer!=lut_return_layer;
    if(parent!=lut_return_parent) {
        lock_object(parent);void *old=lut_return_parent;lut_return_parent=parent;
        if(old)unlock_object(old);
    }
    /* ShowMenu emits a counter update before switching SubPage. A callback
     * in that interval still sees this parent; do not overwrite its baseline
     * with the incoming child's temporary +1. */
    if(changed)lut_return_menu_count=*(int32_t*)((char*)app+0x4c8c);
    lut_return_panel=panel;lut_return_layer=layer;
}
static int lut_entry_is_current(void *entry) {
    void *layer=find_menu_layer(entry),*parent=layer?menu_parent_page(entry,layer):NULL;
    return entry&&entry==lut_entry&&lut_entry_panel&&parent&&
           menu_parent_is_active(parent,layer)&&panel_effectively_visible(lut_entry_panel);
}
static int diagnostics_settings_can_open(void) {
    void *layer=current_menu_layer();if(!layer)return 0;
    void *app=*(void**)((char*)layer+0x188);
    return app&&*(void**)((char*)layer+0xb8)==NULL&&
           *(int32_t*)((char*)app+0x4c8c)==0&&*(int32_t*)((char*)app+0x4c88)==0;
}
static int refresh_native_layout(const char *reason) {
    void *pages_descriptor=dlsym(RTLD_DEFAULT,"ArchwaygPages");
    void *pages_class=dlsym(RTLD_DEFAULT,"__vmt_ArchwayPages");
    void *position_descriptor=dlsym(RTLD_DEFAULT,"DeviceLiveviewgPosition");
    void *position_class=scene_position_class;
    void (*window_update)(void*)=dlsym(RTLD_DEFAULT,"ArchwayPages_onLiveviewWindowUpdate");
    void (*bounds_update)(void*)=dlsym(RTLD_DEFAULT,"ArchwayPages_updateLiveviewBounds");
    if(!get_auto_object||!pages_descriptor||!pages_class||!position_descriptor||
       !position_class||!window_update||!bounds_update)return 0;
    void *pages=get_auto_object(pages_descriptor,pages_class);
    void *position=get_auto_object(position_descriptor,position_class);
    if(!pages||!position)return 0;
    scene_pages=pages;
    scene_position=position;
    const int32_t *window=(const int32_t*)((const char*)position+0x28);
    if(window[0]<=0||window[1]<=0||window[0]>4096||window[1]>4096)return 0;
    gui_log("UI_NATIVE_LAYOUT_REFRESH reason=%s window=%d,%d",reason,window[0],window[1]);
    window_update(pages);
    bounds_update(pages);
    scene_last_layout_refresh_ns=now_ns();
    return 1;
}
/* ui_probe.c records the native invariant used here: MenuLayer is app+0x4b8,
 * LiveviewLayer is app+0x4b0, and the latter's parent is that same app.
 * Do not treat an extension page, a stale captured panel, or a merely empty
 * dialog counter as proof that native Liveview has attached. */
static void *startup_layout_native_app(void) {
    void *layer=current_menu_layer();
    if(!layer||!menu_layer_class||*(void**)layer!=menu_layer_class)return NULL;
    void *app=*(void**)((char*)layer+0x188);
    if(!app||*(void**)((char*)app+0x4b8)!=layer)return NULL;
    void *app_class=*(void**)((char*)app+0x18);
    if(!app_class||(app_class!=osmo_gui_app_class&&app_class!=native_front_app_class))return NULL;
    return app;
}
static int startup_layout_native_idle(void *app) {
    if(!app)return 0;
    if(!owned_page||!get_root||get_root(owned_page)!=app)return 0;
    void *liveview=*(void**)((char*)app+0x4b0);
    if(!liveview||*(void**)((char*)liveview+0x30)!=app)return 0;
    void *layer=*(void**)((char*)app+0x4b8);
    return layer&&*(void**)((char*)layer+0xb8)==NULL&&
           *(int32_t*)((char*)app+0x4c8c)==0&&*(int32_t*)((char*)app+0x4c88)==0;
}
/* Both stock binaries put DialogLayer at app+0x4c0. Its active subpage
 * and ownership below are checked against the running USB frame. */
static int startup_layout_usb_open(void *app) {
    if(!app||!native_dialog_class||!native_usb_frame_class||!*(int32_t*)((char*)app+0x4c88))return 0;
    void *layer=*(void**)((char*)app+0x4c0);
    if(!layer||*(void**)((char*)layer+0x18)!=native_dialog_class||
       *(void**)((char*)layer+0x188)!=app)return 0;
    void *frame=*(void**)((char*)layer+0xb8);
    return frame&&*(void**)((char*)frame+0x18)==native_usb_frame_class&&
           *(void**)((char*)frame+0x30)==layer;
}
static void sync_startup_layout(int power_allowed) {
    static A5GuiStartupLayout state;
    static uint64_t next_probe;
    if(!startup_layout_app) {
        startup_layout_app=startup_layout_native_app();
        if(!startup_layout_app)return;
        lock_object(startup_layout_app);
    }
    int usb_open=startup_layout_usb_open(startup_layout_app);
    if(a5_gui_startup_layout_note_usb(&state,usb_open))
        gui_log("UI_STARTUP_LAYOUT_USB open=%d",usb_open);
    if(state.finished)return;
    if(!power_allowed||usb_open)return;
    uint64_t now=now_ns();
    if(startup_layout_power_interrupted) {
        startup_layout_power_interrupted=0;
        (void)a5_gui_startup_layout_due(&state,now,0);
    }
    if(now<next_probe)return;
    next_probe=now+250000000ULL;
    int ready=camera_object&&get_capture_in_progress&&
              !get_capture_in_progress(camera_object)&&
              access(A5_JOB,F_OK)!=0&&startup_layout_native_idle(startup_layout_app);
    if(!a5_gui_startup_layout_due(&state,now,ready))return;
    /* Native setters can emit signals. Keep this work outside their nesting. */
    int previous=in_hook;
    in_hook=1;
    if(refresh_native_layout("startup"))state.finished=1;
    in_hook=previous;
}
static int diagnostics_back_current(void) {
    void *layer=current_menu_layer();void *p=layer?*(void**)((char*)layer+0xb8):NULL;
    if(!p&&menu_parent_is_active(lut_return_parent,layer))p=lut_return_parent;
    void *base=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiOsmoBasePage");
    if(!p||!base||*(void**)((char*)p+0x30)!=layer)return 0;
    void **type=*(void***)p;int valid=0;
    for(unsigned i=0;i<20&&type;i++) {
        if(*(uint32_t*)type!=0x434c4153U)break;
        if(type==base){valid=1;break;}
        type=(void**)type[2];
    }
    if(!valid)return 0;
    void **v=*(void***)p;void(*back)(void*)=(void*)v[0x150/8];
    if(!back)return 0;back(p);return 1;
}
static void schedule_lut_redraw(void) {
    lut_redraw_remaining=2;lut_redraw_at=now_ns()+40000000ULL;
}
static void redraw_lut_if_due(void) {
    if(!lut_redraw_remaining||signal_depth||in_hook||!invalidate_area||!get_root)return;
    if(!lut_page_is_current()){lut_redraw_remaining=0;return;}
    uint64_t now=now_ns();if(now<lut_redraw_at)return;
    void *root=get_root(lut_menu_page);if(!root){lut_redraw_remaining=0;return;}
    Slot rect=get_bounds(root);
    int previous=in_hook;in_hook=1;
    invalidate_area(root,(uint64_t)rect.a,(uint64_t)rect.b);
    in_hook=previous;--lut_redraw_remaining;lut_redraw_at=now+120000000ULL;
    gui_log("LUT_NATIVE_INVALIDATE remaining=%u page=%p",lut_redraw_remaining,lut_menu_page);
}
static void clear_catalog_scan(const char *reason) {
    void *entry=catalog_scan_entry;
    catalog_scan_pending=0;catalog_scan_entry=NULL;catalog_scan_layer=NULL;catalog_scan_parent_page=NULL;
    catalog_scan_panel_bounds=(Slot){0,0};
    if(entry==lut_entry)lut_entry_label(entry);
    gui_log("LUT_SCAN_CANCEL reason=%s",reason);
}

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void *menu_new_utf8(const char *text) {
    if(!new_string_utf8||!text)return NULL;
    size_t n=strlen(text);
    return n<=UINT32_MAX?new_string_utf8(text,(uint32_t)n):NULL;
}

static void gui_log(const char *format, ...) {
    FILE *f = fopen(A5_RUN "/gui.log", "a");
    if (!f) return;
    va_list ap;
    fprintf(f, "%llu pid=%ld ", (unsigned long long)now_ns(),(long)getpid());
    va_start(ap, format); vfprintf(f, format, ap); va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static void gui_font_trace(const char *text) { gui_log("%s",text); }

/* Small local SHA-256 implementation: hashing /proc/self/exe avoids enabling
 * merely because a similarly laid-out display executable exports these names. */
typedef struct { uint32_t h[8]; uint64_t bits; unsigned char block[64]; size_t used; } Sha256;
typedef struct { uint32_t h[4]; uint64_t bits; unsigned char block[64]; size_t used; } Md5;
static const uint32_t sha_k[64] = {
  0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
  0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
  0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
  0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
  0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
  0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
  0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
  0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
};
static uint32_t rr(uint32_t x, unsigned n) { return (x >> n) | (x << (32 - n)); }
static void sha_block(Sha256 *s, const unsigned char *p) {
    uint32_t w[64], a,b,c,d,e,f,g,h,t1,t2;
    for (unsigned i=0;i<16;i++) w[i]=((uint32_t)p[i*4]<<24)|((uint32_t)p[i*4+1]<<16)|((uint32_t)p[i*4+2]<<8)|p[i*4+3];
    for (unsigned i=16;i<64;i++) w[i]=(rr(w[i-15],7)^rr(w[i-15],18)^(w[i-15]>>3))+w[i-16]+(rr(w[i-2],17)^rr(w[i-2],19)^(w[i-2]>>10))+w[i-7];
    a=s->h[0];b=s->h[1];c=s->h[2];d=s->h[3];e=s->h[4];f=s->h[5];g=s->h[6];h=s->h[7];
    for (unsigned i=0;i<64;i++) { t1=h+(rr(e,6)^rr(e,11)^rr(e,25))+((e&f)^((~e)&g))+sha_k[i]+w[i]; t2=(rr(a,2)^rr(a,13)^rr(a,22))+((a&b)^(a&c)^(b&c)); h=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2; }
    s->h[0]+=a;s->h[1]+=b;s->h[2]+=c;s->h[3]+=d;s->h[4]+=e;s->h[5]+=f;s->h[6]+=g;s->h[7]+=h;
}
static void sha_init(Sha256 *s) { static const uint32_t v[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}; memcpy(s->h,v,sizeof(v));s->bits=0;s->used=0; }
static void sha_put(Sha256 *s, const unsigned char *p, size_t n) { s->bits+=(uint64_t)n*8; while(n){size_t k=64-s->used;if(k>n)k=n;memcpy(s->block+s->used,p,k);s->used+=k;p+=k;n-=k;if(s->used==64){sha_block(s,s->block);s->used=0;}} }
static void sha_final(Sha256 *s, unsigned char out[32]) { uint64_t bits=s->bits; unsigned char one=0x80, zero=0; sha_put(s,&one,1); while(s->used!=56) sha_put(s,&zero,1); for(int i=7;i>=0;i--){unsigned char b=(unsigned char)(bits>>(i*8));sha_put(s,&b,1);} for(unsigned i=0;i<8;i++){out[i*4]=s->h[i]>>24;out[i*4+1]=s->h[i]>>16;out[i*4+2]=s->h[i]>>8;out[i*4+3]=s->h[i];} }
static uint32_t md5_rl(uint32_t x,unsigned n) { return (x<<n)|(x>>(32-n)); }
static void md5_block(Md5 *s,const unsigned char *p) { static const uint32_t k[64]={0xd76aa478,0xe8c7b756,0x242070db,0xc1bdceee,0xf57c0faf,0x4787c62a,0xa8304613,0xfd469501,0x698098d8,0x8b44f7af,0xffff5bb1,0x895cd7be,0x6b901122,0xfd987193,0xa679438e,0x49b40821,0xf61e2562,0xc040b340,0x265e5a51,0xe9b6c7aa,0xd62f105d,0x02441453,0xd8a1e681,0xe7d3fbc8,0x21e1cde6,0xc33707d6,0xf4d50d87,0x455a14ed,0xa9e3e905,0xfcefa3f8,0x676f02d9,0x8d2a4c8a,0xfffa3942,0x8771f681,0x6d9d6122,0xfde5380c,0xa4beea44,0x4bdecfa9,0xf6bb4b60,0xbebfbc70,0x289b7ec6,0xeaa127fa,0xd4ef3085,0x04881d05,0xd9d4d039,0xe6db99e5,0x1fa27cf8,0xc4ac5665,0xf4292244,0x432aff97,0xab9423a7,0xfc93a039,0x655b59c3,0x8f0ccc92,0xffeff47d,0x85845dd1,0x6fa87e4f,0xfe2ce6e0,0xa3014314,0x4e0811a1,0xf7537e82,0xbd3af235,0x2ad7d2bb,0xeb86d391}; static const unsigned char r[64]={7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21}; uint32_t w[16],a=s->h[0],b=s->h[1],c=s->h[2],d=s->h[3]; for(unsigned i=0;i<16;i++)w[i]=(uint32_t)p[i*4]|((uint32_t)p[i*4+1]<<8)|((uint32_t)p[i*4+2]<<16)|((uint32_t)p[i*4+3]<<24); for(unsigned i=0;i<64;i++){uint32_t f;unsigned g;if(i<16){f=(b&c)|(~b&d);g=i;}else if(i<32){f=(d&b)|(~d&c);g=(5*i+1)&15;}else if(i<48){f=b^c^d;g=(3*i+5)&15;}else{f=c^(b|~d);g=(7*i)&15;}uint32_t t=d;d=c;c=b;b+=md5_rl(a+f+k[i]+w[g],r[i]);a=t;}s->h[0]+=a;s->h[1]+=b;s->h[2]+=c;s->h[3]+=d; }
static void md5_init(Md5 *s){s->h[0]=0x67452301;s->h[1]=0xefcdab89;s->h[2]=0x98badcfe;s->h[3]=0x10325476;s->bits=0;s->used=0;}
static void md5_put(Md5*s,const unsigned char*p,size_t n){s->bits+=(uint64_t)n*8;while(n){size_t k=64-s->used;if(k>n)k=n;memcpy(s->block+s->used,p,k);s->used+=k;p+=k;n-=k;if(s->used==64){md5_block(s,s->block);s->used=0;}}}
static void md5_final(Md5*s,unsigned char out[16]){uint64_t bits=s->bits;unsigned char one=0x80,zero=0;md5_put(s,&one,1);while(s->used!=56)md5_put(s,&zero,1);for(unsigned i=0;i<8;i++){unsigned char b=(unsigned char)(bits>>(i*8));md5_put(s,&b,1);}for(unsigned i=0;i<4;i++)for(unsigned j=0;j<4;j++)out[i*4+j]=(unsigned char)(s->h[i]>>(j*8));}
static const GuiProfile *exact_gui_binary(void) {
    int fd=open("/proc/self/exe",O_RDONLY|O_CLOEXEC); if(fd<0) return NULL;
    Sha256 s; Md5 m; unsigned char digest[32], md5[16], buf[32768]; char hex[65], md5hex[33]; ssize_t n; sha_init(&s);md5_init(&m);
    while((n=read(fd,buf,sizeof(buf)))>0) { sha_put(&s,buf,(size_t)n);md5_put(&m,buf,(size_t)n); }
    close(fd); if(n<0) return NULL; sha_final(&s,digest);md5_final(&m,md5);
    for(unsigned i=0;i<32;i++) snprintf(hex+i*2,3,"%02x",digest[i]);
    for(unsigned i=0;i<16;i++) snprintf(md5hex+i*2,3,"%02x",md5[i]);
    for (size_t i=0;i<sizeof(gui_profiles)/sizeof(gui_profiles[0]);i++)
        if ((gui_profiles[i].sha256 && !strcmp(hex,gui_profiles[i].sha256)) || !strcmp(md5hex,gui_profiles[i].md5)) return &gui_profiles[i];
    return NULL;
}

static int on_ui_thread(void) { return ui_thread_known && pthread_equal(pthread_self(), ui_thread); }
static uint64_t pack_point(int32_t x, int32_t y) { return (uint32_t)x | ((uint64_t)(uint32_t)y << 32); }
/* Encoder-verified OsmoGuiOsmoApp_DriveMultiTouchMovement projection for the
 * observed rotation=3 main display: driver(rawx,rawy)->logical(rawy,400-rawx).
 * Diagnostics accept logical panel coordinates and invert only this proven
 * case, preserving the app's capture/override event path. */
static int logical_driver_point(void *root,int x,int y,uint64_t *out) {
    if(!root||!out||x<0||x>=712||y<0||y>=400||!osmo_gui_app_class||
       *(void**)((char*)root+0x18)!=osmo_gui_app_class||*(uint32_t*)((char*)root+0x4cd0)!=3)return 0;
    *out=pack_point(400-y,x);return 1;
}
static int32_t point_y(uint64_t point) { return (int32_t)(point>>32); }
static uint64_t point_with_y(uint64_t point,int32_t y) { return (uint32_t)point|((uint64_t)(uint32_t)y<<32); }
/* Same-binary HandleEvent consumes these exact typed point properties:
 * MaxOffset +0x110, MinOffset +0x118, Offset +0x120. This is deliberately
 * guarded to one embedded DjiWebView2SlideTouchHandler of the 6->7 panel. */
static void restore_lut_scroll_extent(void *panel) {
    if(!lut_scroll_extended||panel!=lut_scroll_panel||!lut_entry||lut_entry_original_count!=6||lut_entry_index!=6)return;
    void **items=(void**)((char*)panel+0x1f0);uint32_t *count=(uint32_t*)((char*)panel+0x2468);void *handler=(char*)panel+0xa20;
    if(*count==7&&items[6]==lut_entry&&*(void**)((char*)lut_entry+0x30)==panel&&
       dji_slide_touch_handler_class&&*(void**)((char*)handler+0x18)==dji_slide_touch_handler_class&&
       *(uint64_t*)((char*)handler+0x118)==lut_scroll_written_min) {
        *(uint64_t*)((char*)handler+0x118)=lut_scroll_old_min;
        gui_log("LUT_SCROLL_RESTORE min_y=%d",point_y(lut_scroll_old_min));
    }
    lut_scroll_extended=0;lut_scroll_panel=NULL;
}
static void extend_lut_scroll_extent(void *panel) {
    if(!panel||!lut_entry||lut_entry_original_count!=6||lut_entry_index!=6||lut_scroll_extended)return;
    void **items=(void**)((char*)panel+0x1f0);uint32_t *count=(uint32_t*)((char*)panel+0x2468);void *handler=(char*)panel+0xa20;
    Slot viewport=get_bounds(panel),content=get_bounds(lut_entry);int vw=(int32_t)(uintptr_t)viewport.b-(int32_t)(uintptr_t)viewport.a,vh=(int32_t)((uintptr_t)viewport.b>>32)-(int32_t)((uintptr_t)viewport.a>>32);
    uint64_t maximum=*(uint64_t*)((char*)handler+0x110),minimum=*(uint64_t*)((char*)handler+0x118),offset=*(uint64_t*)((char*)handler+0x120);
    if(*count!=7||items[6]!=lut_entry||*(void**)((char*)lut_entry+0x30)!=panel||!group_get_embedded||!group_get_embedded(lut_entry)||
       !dji_slide_touch_handler_class||*(void**)((char*)handler+0x18)!=dji_slide_touch_handler_class||vw!=712||vh!=400||
       point_y(maximum)!=0||point_y(minimum)>0||point_y(offset)>0||point_y(offset)<point_y(minimum)||
       (int32_t)((uintptr_t)content.b>>32)<=0)return;
    int32_t target=vh-((int32_t)((uintptr_t)content.b>>32)-point_y(offset));
    if(target>=point_y(minimum)||target>=0||target<-400)return;
    lut_scroll_panel=panel;lut_scroll_old_min=minimum;lut_scroll_written_min=point_with_y(minimum,target);
    *(uint64_t*)((char*)handler+0x118)=lut_scroll_written_min;lut_scroll_extended=1;
    gui_log("LUT_SCROLL_EXTEND old_min_y=%d offset_y=%d bottom=%d new_min_y=%d",point_y(minimum),point_y(offset),(int32_t)((uintptr_t)content.b>>32),target);
}

static int sync_touch_rect_for(void *view, void *handler, Slot *last, const char *tag) {
    if (!view || !handler || !get_bounds || !point1 || !point2 || !point3 || !point4) return 0;
    Slot r=get_bounds(view);
    int32_t left=(int32_t)(uintptr_t)r.a, top=(int32_t)((uintptr_t)r.a>>32);
    int32_t right=(int32_t)(uintptr_t)r.b, bottom=(int32_t)((uintptr_t)r.b>>32);
    Slot page=get_bounds(owned_page);
    int32_t width=(int32_t)(uintptr_t)page.b-(int32_t)(uintptr_t)page.a;
    int32_t height=(int32_t)((uintptr_t)page.b>>32)-(int32_t)((uintptr_t)page.a>>32);
    if(right<=left||bottom<=top||left<0||top<0||right>width||bottom>height)return 0;
    if(r.a==last->a&&r.b==last->b)return 1;
    /* Same-binary SlideBar Init@8d0afc..8d0b38: P1=LT P2=RT P3=RB P4=LB.
     * Reversing only the top edge creates a self-intersecting touch polygon. */
    point1(handler,pack_point(left,top)); point2(handler,pack_point(right,top));
    point3(handler,pack_point(right,bottom)); point4(handler,pack_point(left,bottom));
    if((quad_rect&&!quad_rect(handler))||
       (quad_inside&&!quad_inside(handler,pack_point((left+right)/2,(top+bottom)/2)))) {
        gui_log("GUI_QUAD_REJECT tag=%s ltrb=%d,%d,%d,%d",tag,left,top,right,bottom);return 0;
    }
    *last=r;
    gui_log("GUI_RECT tag=%s ltrb=%d,%d,%d,%d",tag,left,top,right,bottom);
    gui_log("GUI_QUAD_OK tag=%s rect_api=%d inside_api=%d",tag,quad_rect!=NULL,quad_inside!=NULL);
    return 1;
}

static void *aspect_active_menu(void) {
    void *root=owned_page&&get_root?get_root(owned_page):NULL;
    if(root&&root!=aspect_app) {
        void *layer=*(void**)((char*)root+0x4b8);
        if(layer&&*(void**)layer==menu_layer_class&&*(void**)((char*)layer+0x188)==root) {
            lock_object(root);
            if(aspect_app)unlock_object(aspect_app);
            aspect_app=root;
        }
    }
    if(!aspect_app)return NULL;
    void *layer=*(void**)((char*)aspect_app+0x4b8);
    if(!layer||*(void**)layer!=menu_layer_class||*(void**)((char*)layer+0x188)!=aspect_app)
        return NULL;
    void *page=*(void**)((char*)layer+0xb8);
    return page&&*(void**)((char*)page+0x18)==aspect_mode_class&&
           *(void**)((char*)page+0x30)==layer&&group_get_visible(page)?page:NULL;
}

static int write_aspect(A5PhotoCrop aspect) {
    if(aspect==A5_PHOTO_FULL)return !unlink(A5_PHOTO_ASPECT)||errno==ENOENT;
    if(a5_zoom()!=1&&!write_zoom_atomically(1))return 0;
    char path[160];
    snprintf(path,sizeof(path),A5_RUN "/.gui-aspect-%ld-%llu",
             (long)getpid(),(unsigned long long)now_ns());
    int fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0)return 0;
    const char *value=aspect==A5_PHOTO_SQUARE?"s\n":"w\n";
    int ok=write(fd,value,2)==2;
    if(close(fd))ok=0;
    if(ok&&rename(path,A5_PHOTO_ASPECT))ok=0;
    if(!ok)unlink(path);
    return ok;
}

/* The native page consumes an EnumOption. Supply one owned by the
 * extension at the same boundary as the stock mode-status callback.
 * No writes to the global DJI model or the native list's item storage. */
enum { ASPECT_STOCK_COUNT=4, ASPECT_L43_INDEX=3, ASPECT_SQUARE_INDEX=4, ASPECT_SCOPE_INDEX=5 };

static int ascii_equal(const uint16_t *value,const char *ascii) {
    if(!value)return 0;
    while(*ascii&&*value==(unsigned char)*ascii){++value;++ascii;}
    return !*ascii&&!*value;
}

static int aspect_photo_supported_now(void) {
    char state=a5_photo_crop_status();
    return (state=='1'||state=='2')&&camera_object&&aspect_is_normal_photo&&aspect_is_normal_photo(camera_object);
}

static unsigned aspect_native_index(void) {
    return ((unsigned(*)(void*))aspect_original_dispatch[0x70/8])(aspect_stock_model);
}

static unsigned aspect_get_index(void *model) {
    (void)model;
    A5PhotoCrop crop=aspect_pending?aspect_pending:a5_photo_aspect();
    if(crop==A5_PHOTO_SQUARE)return ASPECT_SQUARE_INDEX;
    if(crop==A5_PHOTO_SCOPE)return ASPECT_SCOPE_INDEX;
    return aspect_native_index();
}

static unsigned aspect_get_count(void *model) {
    (void)model;
    return ASPECT_STOCK_COUNT+2;
}

static unsigned aspect_get_value(void *model) {
    (void)model;
    return ((unsigned(*)(void*))aspect_original_dispatch[0x58/8])(aspect_stock_model);
}

static void *aspect_get_string(void *model,unsigned index) {
    (void)model;
    if(index==ASPECT_SQUARE_INDEX)return new_string("L (1:1)");
    if(index==ASPECT_SCOPE_INDEX)return new_string("L (2.39:1)");
    return ((void*(*)(void*,unsigned))aspect_original_dispatch[0x80/8])(aspect_stock_model,index);
}

static void *aspect_get_selected_string(void *model) {
    return aspect_get_string(model,aspect_get_index(model));
}

static unsigned aspect_get_value_at(void *model,unsigned index) {
    (void)model;
    if(index==ASPECT_SQUARE_INDEX||index==ASPECT_SCOPE_INDEX)index=ASPECT_L43_INDEX;
    return ((unsigned(*)(void*,unsigned))aspect_original_dispatch[0x88/8])(aspect_stock_model,index);
}

static void *aspect_get_bitmap(void *model,unsigned index) {
    (void)model;
    if(index>=ASPECT_STOCK_COUNT)return NULL;
    return ((void*(*)(void*,unsigned))aspect_original_dispatch[0x90/8])(aspect_stock_model,index);
}

static void aspect_set_index(void *model,unsigned index) {
    if(model!=aspect_model||index>ASPECT_SCOPE_INDEX||in_hook||!on_ui_thread()||
       !gui_power_allows("photo_aspect")||
       !get_capture_in_progress||get_capture_in_progress(camera_object)||access(A5_JOB,F_OK)==0)return;
    void (*stock_set)(void*,unsigned)=(void*)aspect_original_dispatch[0x78/8];
    if(index<ASPECT_STOCK_COUNT) {
        aspect_pending=A5_PHOTO_FULL;
        if(!write_aspect(A5_PHOTO_FULL))return;
        stock_set(aspect_stock_model,index);
        gui_log("PHOTO_ASPECT_SET choice=0 stock_index=%u ok=1",index);
        return;
    }
    if(!aspect_photo_supported_now())return;
    A5PhotoCrop crop=index==ASPECT_SQUARE_INDEX?A5_PHOTO_SQUARE:A5_PHOTO_SCOPE;
    if(aspect_native_index()!=ASPECT_L43_INDEX) {
        aspect_pending=crop;
        aspect_deadline=now_ns()+2500000000ULL;
        stock_set(aspect_stock_model,ASPECT_L43_INDEX);
    }else if(a5_photo_crop_ready()) {
        aspect_pending=A5_PHOTO_FULL;
        gui_log("PHOTO_ASPECT_SET choice=%u ok=%d",(unsigned)crop,write_aspect(crop));
    }
}

static void *aspect_make_model(void *stock) {
    if(aspect_model)return stock==aspect_stock_model?aspect_model:NULL;
    uintptr_t *native=*(uintptr_t**)stock;
    if(native!=enum_option_class||*(void**)((char*)stock+0x18)!=enum_option_class||
       ((unsigned(*)(void*))native[0x68/8])(stock)!=ASPECT_STOCK_COUNT||
       !ascii_equal(((void*(*)(void*,unsigned))native[0x80/8])(stock,ASPECT_L43_INDEX),"L (4:3)"))
        return NULL;
    void *model=new_object(enum_option_class,NULL);
    if(!model)return NULL;
    lock_object(model);
    /* +0x40 is the observed value's typed XRef (24 bytes); the stock
     * title is a managed string at +0x58. No setter XRef is copied. */
    memcpy((char*)model+0x40,(char*)stock+0x40,24);
    *(void**)((char*)model+0x58)=*(void**)((char*)stock+0x58);
    memcpy(aspect_dispatch,native,sizeof(aspect_dispatch));
    aspect_dispatch[0x58/8]=(uintptr_t)aspect_get_value;
    aspect_dispatch[0x68/8]=(uintptr_t)aspect_get_count;
    aspect_dispatch[0x70/8]=(uintptr_t)aspect_get_index;
    aspect_dispatch[0x78/8]=(uintptr_t)aspect_set_index;
    aspect_dispatch[0x80/8]=(uintptr_t)aspect_get_string;
    aspect_dispatch[0x88/8]=(uintptr_t)aspect_get_value_at;
    aspect_dispatch[0x90/8]=(uintptr_t)aspect_get_bitmap;
    aspect_dispatch[0xd0/8]=(uintptr_t)aspect_get_selected_string;
    aspect_stock_model=stock;
    aspect_original_dispatch=native;
    *(uintptr_t**)model=aspect_dispatch;
    return aspect_model=model;
}

static void aspect_mode_status(void *page) {
    aspect_stock_mode_status(page);
    if(!on_ui_thread()||!gui_power_allows("aspect_bind")||!aspect_photo_supported_now()||
       !aspect_bind_model||!aspect_metadata_descriptor||!aspect_metadata_class||!enum_option_class)return;
    void *metadata=get_auto_object(aspect_metadata_descriptor,aspect_metadata_class);
    void *stock=*(void**)((char*)page+0x6d0);
    if(!metadata||stock!=(char*)metadata+0x1348)return;
    void *proxy=aspect_make_model(stock);
    if(!proxy)return;
    aspect_bind_model(page,proxy);
    gui_log("PHOTO_ASPECT_PREBIND page=%p stock=%p proxy=%p items_before_layout=%u",
        page,stock,proxy,*(unsigned*)((char*)page+0x18a8));
}

static void aspect_set_caption(void *page,A5PhotoCrop selected) {
    if(!page||!aspect_model||*(void**)((char*)page+0x6d0)!=aspect_model||
       !hud_string||selected==A5_PHOTO_FULL)return;
    A5Nv12Window window=a5_photo_geometry(selected).window;
    char label[24];
    snprintf(label,sizeof(label),"%.1f MP",(double)window.width*window.height/1000000.0);
    void *caption=(char*)page+0x4cf0;
    if(!ascii_equal(*(const uint16_t**)((char*)caption+0x88),label)) {
        hud_string(caption,new_string(label));
        gui_log("PHOTO_ASPECT_MP choice=%u text=%s",(unsigned)selected,label);
    }
}

static void aspect_middle_changed(void *page) {
    aspect_update_middle(page);
    if(on_ui_thread()&&gui_power_allows("aspect_caption")&&aspect_photo_supported_now())
        aspect_set_caption(page,a5_photo_aspect());
}

static void refresh_aspect_choices(void) {
    if(aspect_pending&&a5_photo_crop_ready()) {
        A5PhotoCrop pending=aspect_pending;
        aspect_pending=A5_PHOTO_FULL;
        gui_log("PHOTO_ASPECT_SET choice=%u ok=%d pending=1",(unsigned)pending,write_aspect(pending));
    }else if(aspect_pending&&now_ns()>aspect_deadline) {
        aspect_pending=A5_PHOTO_FULL;
        gui_log("PHOTO_ASPECT_PENDING_TIMEOUT");
    }
    if(aspect_photo_supported_now())
        aspect_set_caption(aspect_active_menu(),a5_photo_aspect());
}

static void sync_aspect_grid(A5PhotoCrop aspect) {
    if(!aspect_grid||!grid_image_class||!grid_image_set_bounds||!owned_page||!get_root(owned_page))return;
    const size_t offsets[]={0x3b8,0xde8};
    if(aspect==A5_PHOTO_FULL) {
        for(unsigned i=0;i<2;i++)if(grid_images[i].active) {
            void *image=(char*)aspect_grid+offsets[i];
            if(*(void**)((char*)image+0x18)==grid_image_class) {
                Slot current=get_bounds(image);
                if(current.a==grid_images[i].applied.a&&current.b==grid_images[i].applied.b)
                    grid_image_set_bounds(image,(uint64_t)grid_images[i].stock.a,(uint64_t)grid_images[i].stock.b);
            }
            grid_images[i].active=0;
        }
        return;
    }
    if(!grid_pages&&grid_pages_descriptor&&grid_pages_class)
        grid_pages=get_auto_object(grid_pages_descriptor,grid_pages_class);
    if(!grid_pages)return;
    Slot native,canvas=get_bounds(owned_page);
    memcpy(&native,(char*)grid_pages+0x1328,sizeof(native));
    int cw=(int32_t)(uintptr_t)canvas.b-(int32_t)(uintptr_t)canvas.a;
    int ch=point_y((uint64_t)canvas.b)-point_y((uint64_t)canvas.a);
    int nw=(int32_t)(uintptr_t)native.b-(int32_t)(uintptr_t)native.a;
    int nh=point_y((uint64_t)native.b)-point_y((uint64_t)native.a);
    if(cw<100||cw>2048||ch<100||ch>2048||nw<100||nh<100)return;
    A5Nv12Window sample=a5_photo_preview_window(640,480,aspect);
    unsigned sw=nw>=nh?sample.width:sample.height;
    unsigned sh=nw>=nh?sample.height:sample.width;
    int w=cw,h=(int)((unsigned)cw*sh/sw);
    if(h>ch){h=ch;w=(int)((unsigned)ch*sw/sh);}
    /* The stock bitmap already uses StretchToFill. Resize the rendered
     * image itself, leaving the stock grid setting and other overlays alone. */
    void *portrait=(char*)aspect_grid+0xa30;
    for(unsigned i=0;i<2;i++) {
        void *image=(char*)aspect_grid+offsets[i];
        void *owner=i?portrait:aspect_grid;
        if(*(void**)((char*)image+0x18)!=grid_image_class||
           *(void**)((char*)image+0x30)!=owner||
           !(*(unsigned*)((char*)image+0x94)&0x100U))continue;
        int x=(cw-w)/2,y=(ch-h)/2;
        if(i) {
            if(!group_get_visible(portrait)||*(void**)((char*)portrait+0x30)!=aspect_grid)continue;
            Slot parent=get_bounds(portrait);
            x-=(int32_t)(uintptr_t)parent.a;y-=point_y((uint64_t)parent.a);
        }
        Slot current=get_bounds(image);
        Slot desired={(void*)pack_point(x,y),(void*)pack_point(x+w,y+h)};
        if(desired.a==current.a&&desired.b==current.b)continue;
        if(!grid_images[i].active||current.a!=grid_images[i].applied.a||current.b!=grid_images[i].applied.b)
            grid_images[i].stock=current;
        grid_image_set_bounds(image,(uint64_t)desired.a,(uint64_t)desired.b);
        current=get_bounds(image);
        if(current.a==desired.a&&current.b==desired.b) {
            grid_images[i].applied=desired;
            grid_images[i].active=1;
            gui_log("PHOTO_ASPECT_GRID_IMAGE choice=%u offset=%zx bounds=%d,%d,%d,%d",(unsigned)aspect,
                    offsets[i],x,y,x+w,y+h);
        }
    }
}

static void *replace_crop_caption(const uint16_t *text,const char *replacement) {
    static const char *const forms[]={"L (4:3)","L (1:1)","L (2.39:1)"};
    uint16_t out[192];
    if(!text||!new_string_wide)return NULL;
    size_t n=0;
    while(n<160&&text[n])n++;
    if(n==160)return NULL;
    size_t size=strlen(replacement);
    for(unsigned form=0;form<sizeof(forms)/sizeof(forms[0]);form++) {
        const char *from=forms[form];
        if(!strcmp(from,replacement))continue;
        size_t from_size=strlen(from);
        for(size_t i=0;i+from_size<=n;i++) {
            size_t k=0;
            while(k<from_size&&text[i+k]==(unsigned char)from[k])k++;
            if(k!=from_size)continue;
            memcpy(out,text,i*sizeof(*out));
            for(k=0;k<size;k++)out[i+k]=(unsigned char)replacement[k];
            memcpy(out+i+size,text+i+from_size,(n-i-from_size+1)*sizeof(*out));
            return new_string_wide(out);
        }
    }
    return NULL;
}

static void sync_aspect_mode_label(A5PhotoCrop aspect) {
    if(!owned_page||!cam_mode_class||!get_root(owned_page))return;
    void *view=(char*)owned_page+0x7cd0;
    if(*(void**)((char*)view+0x18)!=cam_mode_class||*(void**)((char*)view+0x30)!=owned_page)
        return;
    if(aspect==A5_PHOTO_FULL) {
        if(last_cropped_caption==view&&stock_photo_caption&&aspect_photo_supported_now())
            stock_photo_caption(view);
        last_cropped_caption=NULL;
        return;
    }
    const char *label=aspect==A5_PHOTO_SQUARE?"L (1:1)":"L (2.39:1)";
    unsigned changed=0;
    for(unsigned i=0;i<3;i++)if(cam_mode_text_setters[i]) {
        const uint16_t *original=*(const uint16_t**)((char*)view+0x4628+i*8);
        void *replacement=replace_crop_caption(original,label);
        if(replacement){cam_mode_text_setters[i](view,replacement);changed++;}
    }
    if(changed) {
        last_cropped_caption=view;
        gui_log("PHOTO_ASPECT_BOTTOM choice=%u text=%s levels=%u",(unsigned)aspect,label,changed);
    }
}

static int read_engineering_ui(void) {
    int fd = open("/data/local/a5-2x/show-engineering-ui", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return 0;
    char marker[3];
    struct stat info;
    int enabled = fstat(fd, &info) == 0 && S_ISREG(info.st_mode) &&
        read(fd, marker, sizeof(marker)) == 2 && marker[0] == '1' && marker[1] == '\n';
    close(fd);
    return enabled;
}

static void engineering_factory_text(void *page) {
    /* The exact disp0/disp1 stock callbacks both pass this embedded view to
     * CoreGroup__OnSetVisible. The system FactoryMode observer stays intact. */
    void *view = (char *)page + 0xee98;
    if (show_engineering_ui) stock_factory_text(page);
    else factory_text_set_visible(view, 0);
    gui_log("ENGINEERING_UI factory_text enabled=%d visible=%d", show_engineering_ui,
            group_get_visible ? (int)group_get_visible(view) : -1);
}

static void engineering_debug_page(void *page) {
    int allowed = read_engineering_ui();
    gui_log("ENGINEERING_UI debug_page allowed=%d", allowed);
    if (allowed) stock_debug_page(page);
}

static void refresh_engineering_ui(uint64_t now) {
    if (now < engineering_ui_next_check || !stock_factory_text ||
        !factory_text_set_visible || !candidate_page || !get_root(candidate_page)) return;
    engineering_ui_next_check = now + 500000000ULL;
    int current = read_engineering_ui();
    if (current == show_engineering_ui) return;
    show_engineering_ui = current;
    engineering_factory_text(candidate_page);
    gui_log("%s enabled=%d", "A5_ENGINEERING_UI_LIVE", current);
}

static void sync_factory_debug(uint64_t now) {
    if(debug_synced||!debug_model||!debug_get_flag||!stock_debug_observer||
       !advanced_descriptor||!advanced_class)return;
    if(!debug_sync_due){debug_sync_due=now+2500000000ULL;debug_sync_end=now+120000000000ULL;}
    if(now<debug_sync_due)return;
    if(now>debug_sync_end){debug_synced=1;return;}
    debug_sync_due=now+1000000000ULL;
    void *advanced=get_auto_object(advanced_descriptor,advanced_class);
    if(!advanced||*(uint8_t*)((char*)advanced+0x20)!=1)return;
    unsigned before=debug_get_flag(debug_model);
    if(before==2){debug_synced=1;return;}
    if(before!=1)return;
    stock_debug_observer(debug_model);
    unsigned after=debug_get_flag(debug_model);
    debug_synced=after==2;
    gui_log("UI_FACTORY_DEBUG_SYNC native_advanced=1 before=%u after=%u",before,after);
}

static int sync_touch_rect(void) {
    return sync_touch_rect_for(owned_icon,owned_handler,&last_bounds,"zoom");
}

static int valid_lut_setting(A5LutSetting setting) {
    return (!setting.id || a5_catalog_lookup(setting.id,NULL)) && setting.strength >= 10 && setting.strength <= 100 && !(setting.strength % 10);
}

/* runtime.h deliberately supplies an OFF/60 fallback for consumers that only
 * need an effective value.  UI writes need a stronger contract: a missing or
 * malformed persistent setting is a getter failure, not permission to write a
 * replacement.  Read it strictly and also require it to agree with the
 * runtime getter before enabling either control. */
static int lut_selected_strict(A5LutSetting *out) {
    char text[64]={0},extra=0; unsigned id=0,strength=0;
    int fd=open(A5_LUT_SETTING,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    if(fd<0)return 0;
    struct stat st; ssize_t n=-1;
    if(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_size>0&&st.st_size<(off_t)sizeof(text))
        n=read(fd,text,sizeof(text)-1);
    close(fd);
    if(n<=0||sscanf(text,"%u %u %c",&id,&strength,&extra)!=2)return 0;
    A5LutSetting raw={id,strength},got=a5_lut_selected();
    if(!valid_lut_setting(raw)||got.id!=raw.id||got.strength!=raw.strength)return 0;
    *out=got;return 1;
}

static A5LutMenuContext lut_context_current(void) {
    if(a5_photo_feature(A5_FEATURE_LUT)&&gui_photo_mode())return (A5LutMenuContext){A5_LUT_MENU_PHOTO,0};
#ifndef A5_GUI_PHOTO_ONLY
    A5VideoContext video=a5_video_context();
    if(video.mode==1)return (A5LutMenuContext){A5_LUT_MENU_VIDEO,video.profile};
#endif
    return (A5LutMenuContext){A5_LUT_MENU_NONE,0};
}

static int lut_context_matches(const A5LutMenuContext *context) {
    if(!context)return 0;
    if(context->source==A5_LUT_MENU_PHOTO)return a5_photo_feature(A5_FEATURE_LUT)&&gui_photo_mode();
    if(context->source==A5_LUT_MENU_VIDEO) {
        A5VideoContext video=a5_video_context();
        return video.mode==1&&video.profile==context->profile;
    }
    return 0;
}

static int lut_context_supported(const A5LutMenuContext *context) {
    if(!lut_context_matches(context))return 0;
    if(context->source==A5_LUT_MENU_PHOTO)return a5_lut_supported();
    return context->source==A5_LUT_MENU_VIDEO&&
           context->profile==A5_VIDEO_PROFILE_STANDARD&&a5_video_supported();
}

static int lut_context_has_error(const A5LutMenuContext *context) {
    return context&&context->source==A5_LUT_MENU_VIDEO?
        access(A5_VIDEO_ERROR,F_OK)==0:access(A5_LUT_ERROR,F_OK)==0;
}

static int video_selected_strict(const A5LutMenuContext *context,A5LutSetting *out) {
    char text[64]={0},extra=0;unsigned id=0,strength=0;
    if(!context||context->source!=A5_LUT_MENU_VIDEO)return 0;
    int fd=open(A5_VIDEO_SETTING,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    if(fd<0)return 0;
    struct stat st;ssize_t n=-1;
    if(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_size>0&&st.st_size<(off_t)sizeof(text))
        n=read(fd,text,sizeof(text)-1);
    close(fd);
    if(n<=0||sscanf(text,"%u %u %c",&id,&strength,&extra)!=2||strength<20||strength>100||strength%20||
       (id&&!a5_catalog_video_is_visible(context->profile,id)))return 0;
    A5LutSetting got=a5_video_selected();
    if(got.id!=id||got.strength!=strength)return 0;
    *out=got;return 1;
}

static int lut_context_selected_strict(const A5LutMenuContext *context,A5LutSetting *out) {
    if(!lut_context_matches(context))return 0;
    return context->source==A5_LUT_MENU_PHOTO?lut_selected_strict(out):video_selected_strict(context,out);
}

static unsigned lut_context_last_style(const A5LutMenuContext *context) {
    return context&&context->source==A5_LUT_MENU_VIDEO?
        a5_video_last_style():a5_lut_last_style();
}

static int lut_context_write(const A5LutMenuContext *context,unsigned id,unsigned strength) {
    return context&&context->source==A5_LUT_MENU_VIDEO?
        a5_video_write(id,strength):a5_lut_write(id,strength);
}

static const char *lut_name(unsigned id) {
    static const char *const names[] = {"OFF","LAN","MEI","JU","ZHU"};
    if(id<sizeof(names)/sizeof(names[0]))return names[id];
    for(unsigned i=0;i<catalog_count;i++)if(catalog_ids[i]==id)return catalog_names[i];
    static A5CatalogEntry entry;
    return a5_catalog_lookup(id,&entry)?entry.name:"SINGLE";
}

static int catalog_rows_refresh(const A5LutMenuContext *context) {
    if(!context||!lut_context_matches(context) ||
       (context->source==A5_LUT_MENU_PHOTO?a5_catalog_snapshot(&catalog_snapshot):
        a5_catalog_video_snapshot(context->profile,&catalog_snapshot)))return 0;
    uint32_t count=0;
    for(uint32_t i=0;i<catalog_snapshot.count;i++) {
        const A5CatalogEntry *entry=&catalog_snapshot.entries[i];
        if(!(entry->flags&A5_CATALOG_VISIBLE))continue;
        if(count>=100) { gui_log("LUT_CATALOG_REJECT visible_over_100");return 0; }
        memcpy(catalog_names[count],entry->name,sizeof(catalog_names[count]));
        catalog_names[count][sizeof(catalog_names[count])-1]=0;
        if(!catalog_names[count][0])return 0;
        catalog_labels[count]=catalog_names[count];catalog_ids[count]=entry->id;count++;
    }
    if(!count)return 0;
    catalog_count=count;catalog_generation=catalog_snapshot.generation;
    return 1;
}

static uint32_t catalog_index_for_id(uint32_t id) {
    for(uint32_t i=0;i<catalog_count;i++)if(catalog_ids[i]==id)return i;
    return 0;
}

/* Place two 100x18 controls immediately left of the native 1x/2x icon.
 * The measured main-display rect is 628,345..696,387 and the square-display
 * rect is 262,287..330,329, so this leaves a 4px gutter and stays in the
 * same lower-corner region without covering the stock icon or shutter. */
static int layout_lut_controls(void) {
    if (!owned_icon || !owned_lut_name || !owned_lut_strength || !set_bounds) return 0;
    Slot icon=get_bounds(owned_icon), page=get_bounds(owned_page);
    int32_t left=(int32_t)(uintptr_t)icon.a, top=(int32_t)((uintptr_t)icon.a>>32);
    int32_t right=(int32_t)(uintptr_t)icon.b, bottom=(int32_t)((uintptr_t)icon.b>>32);
    int32_t width=(int32_t)(uintptr_t)page.b-(int32_t)(uintptr_t)page.a;
    int32_t height=(int32_t)((uintptr_t)page.b>>32)-(int32_t)((uintptr_t)page.a>>32);
    int32_t x1=left-4,x0=x1-100,y0=bottom-40,y1=y0+18,y2=y1+4,y3=y2+18;
    if(right<=left||bottom<=top||x0<0||y0<0||x1>width||y3>height)return 0;
    set_bounds(owned_lut_name,pack_point(x0,y0),pack_point(x1,y1));
    set_bounds(owned_lut_strength,pack_point(x0,y2),pack_point(x1,y3));
    return 1;
}

static int lut_context_busy_or_unavailable(const A5LutMenuContext *context,const char *operation) {
    if(!lut_context_supported(context)) { gui_log("LUT_%s_REJECT context_unsupported source=%u profile=%u",operation,context?context->source:0,context?context->profile:0);return 1; }
    if(context->source==A5_LUT_MENU_VIDEO) {
        if(a5_video_recording()) { gui_log("LUT_%s_REJECT video_recording",operation);return 1; }
        return 0;
    }
    if(access(A5_JOB,F_OK)==0) { gui_log("LUT_%s_REJECT pending_job",operation);return 1; }
    if(!camera_object||!get_capture_in_progress) {
        gui_log("LUT_%s_REJECT capture_state_unavailable camera=%p getter=%p",operation,camera_object,(void *)get_capture_in_progress);
        return 1;
    }
    if(get_capture_in_progress(camera_object)) { gui_log("LUT_%s_REJECT capture_in_progress",operation);return 1; }
    return 0;
}
static int lut_busy_or_unavailable(const char *operation) {
    A5LutMenuContext context=lut_context_current();
    return lut_context_busy_or_unavailable(&context,operation);
}

static int lut_menu_can_write(const char *operation) {
    return gui_ready&&on_ui_thread()&&!in_hook&&gui_power_allows(operation)&&
        !lut_context_busy_or_unavailable(&open_lut_context,operation);
}
/* Photo accepts the user-facing 10% increments.  Video remains on its
 * separately validated 20% contract; this page is shared, not its setting
 * domain. */
static uint32_t lut_menu_strength_count(const A5LutMenuContext *menu) {
    return menu&&menu->source==A5_LUT_MENU_PHOTO?10U:5U;
}
static uint32_t lut_menu_strength_index(const A5LutMenuContext *menu,uint32_t strength) {
    return menu&&menu->source==A5_LUT_MENU_PHOTO?(strength/10U)-1U:(strength/20U)-1U;
}
static uint32_t lut_menu_strength_value(const A5LutMenuContext *menu,uint32_t index) {
    return menu&&menu->source==A5_LUT_MENU_PHOTO?(index+1U)*10U:(index+1U)*20U;
}
static uint32_t lut_menu_get_id(void *context) {
    const A5LutMenuContext *menu=context;
    return lut_context_matches(menu)?catalog_index_for_id(lut_context_last_style(menu)):0;
}
static uint32_t lut_menu_get_strength(void *context) {
    const A5LutMenuContext *menu=context;A5LutSetting s={0,0};
    return lut_context_selected_strict(menu,&s)?lut_menu_strength_index(menu,s.strength):
        lut_menu_strength_index(menu,60U);
}
static void lut_menu_set_id(void *context,uint32_t index) {
    A5LutSetting s={0,0};const A5LutMenuContext *menu=context;
    if(index<catalog_count&&lut_menu_can_write("STYLE")&&lut_context_selected_strict(menu,&s)&&s.id) {
        unsigned id=catalog_ids[index];
        int ok=lut_context_write(menu,id,s.strength);
        if(ok&&s.id!=id)schedule_lut_redraw();
        gui_log("LUT_STYLE_SET source=%u profile=%u id=%u strength=%u generation=%llu ok=%d",menu->source,menu->profile,id,s.strength,(unsigned long long)catalog_generation,ok);
    }
}
static void lut_menu_set_strength(void *context,uint32_t index) {
    A5LutSetting s={0,0};const A5LutMenuContext *menu=context;
    if(index<lut_menu_strength_count(menu)&&lut_menu_can_write("STRENGTH")&&lut_context_selected_strict(menu,&s)) {
        unsigned value=lut_menu_strength_value(menu,index);
        if(lut_context_write(menu,s.id,value)&&s.strength!=value)schedule_lut_redraw();
    }
}
static uint32_t lut_menu_get_enabled(void *context) {
    const A5LutMenuContext *menu=context;A5LutSetting setting={0,0};
    if(!lut_context_selected_strict(menu,&setting)||lut_context_has_error(menu))return 0;
    return setting.id!=0 && (menu->source==A5_LUT_MENU_VIDEO?
        a5_catalog_video_is_visible(menu->profile,setting.id):a5_catalog_is_visible(setting.id));
}
static void lut_menu_set_enabled(void *context,uint32_t enabled) {
    const A5LutMenuContext *menu=context;A5LutSetting setting={0,0};
    if(!lut_menu_can_write("ENABLE")||!lut_context_selected_strict(menu,&setting))return;
    unsigned id=enabled?lut_context_last_style(menu):0;
    int ok=lut_context_write(menu,id,setting.strength);
    if(ok&&setting.id!=id)schedule_lut_redraw();
    gui_log("LUT_ENABLE_SET source=%u profile=%u on=%u id=%u strength=%u ok=%d",menu->source,menu->profile,enabled,id,setting.strength,ok);
}
static A5EwSlot menu_slot(void *object,void(*callback)(void*)) {
    Slot slot=real_new_slot(object,callback);return (A5EwSlot){slot.a,slot.b};
}

static void refresh_lut_controls(void) {
    static void *last_page;static char last_state[192];
    if (!lut_ui_available || !owned_lut_name || !owned_lut_strength) return;
    A5LutSetting selected={0,0},active=a5_lut_active();
    int valid=lut_selected_strict(&selected),photo_lut=a5_photo_feature(A5_FEATURE_LUT)&&gui_photo_mode(),supported=a5_lut_supported();
    Slot icon_bounds=get_bounds(owned_icon);char state[192];
    snprintf(state,sizeof(state),"%d/%d/%d/%u/%u/%u/%u/%d/%p/%p",photo_lut,supported,valid,
             selected.id,selected.strength,active.id,active.strength,access(A5_LUT_ERROR,F_OK)==0,icon_bounds.a,icon_bounds.b);
    if(last_page==owned_page&&!strcmp(last_state,state))return;
    last_page=owned_page;snprintf(last_state,sizeof(last_state),"%s",state);
    if(!photo_lut) {
        group_visible(owned_lut_name,0);group_visible(owned_lut_strength,0);
        if(owned_lut_name_handler)set_enabled(owned_lut_name_handler,0);
        if(owned_lut_strength_handler)set_enabled(owned_lut_strength_handler,0);
        return;
    }
    int inside=layout_lut_controls();
    if (!supported || !inside) {
        set_string(owned_lut_name,new_string("PHOTO LUT"));
        set_string(owned_lut_strength,new_string("SINGLE"));
        group_visible(owned_lut_name,1); group_visible(owned_lut_strength,1);
        if(owned_lut_name_handler)set_enabled(owned_lut_name_handler,0);
        if(owned_lut_strength_handler)set_enabled(owned_lut_strength_handler,0);
        return;
    }
    if (!valid || !valid_lut_setting(active)) {
        set_string(owned_lut_name,new_string("PHOTO LUT"));
        set_string(owned_lut_strength,new_string("SINGLE"));
        if(owned_lut_name_handler)set_enabled(owned_lut_name_handler,0);
        if(owned_lut_strength_handler)set_enabled(owned_lut_strength_handler,0);
        gui_log("LUT_REFRESH_REJECT invalid selected=%u/%u active=%u/%u",selected.id,selected.strength,active.id,active.strength);
        return;
    }
    char name[160],strength[32];
    snprintf(name,sizeof(name),"PHOTO LUT %s",access(A5_LUT_ERROR,F_OK)==0?"ERR":lut_name(selected.id));
    snprintf(strength,sizeof(strength),"STYLE %u％",selected.strength);
    set_string(owned_lut_name,menu_new_utf8(name)); set_string(owned_lut_strength,menu_new_utf8(strength));
    group_visible(owned_lut_name,1); group_visible(owned_lut_strength,1);
    int name_inside=sync_touch_rect_for(owned_lut_name,owned_lut_name_handler,&last_lut_name_bounds,"lut-name");
    int strength_inside=sync_touch_rect_for(owned_lut_strength,owned_lut_strength_handler,&last_lut_strength_bounds,"lut-strength");
    set_enabled(owned_lut_name_handler,(uint8_t)name_inside);
    set_enabled(owned_lut_strength_handler,(uint8_t)strength_inside);
    gui_log("LUT_REFRESH selected=%u/%u active=%u/%u",selected.id,selected.strength,active.id,active.strength);
}

/* Observer-only diagnostic: never creates, rebinds or opens a native page. */
void *a5_photo_lut_hud_view(void) { return owned_lut_hud; }

static void lut_hud_menu_counts(void **owner,int *menu,int *dialog) {
    void *layer=current_menu_layer();void *app=layer?*(void**)((char*)layer+0x188):NULL;
    *owner=app;*menu=app?*(int32_t*)((char*)app+0x4c8c):0;
    *dialog=app?*(int32_t*)((char*)app+0x4c88):0;
}
static void hide_lut_hud_if_blocked(void) {
    if(!hud_shown||!owned_lut_hud||!owned_lut_hud_shadow||!hud_visible)return;
    void *app;int menu,dialog;lut_hud_menu_counts(&app,&menu,&dialog);(void)app;
    if(menu||dialog||!gui_photo_mode()||!a5_photo_feature(A5_FEATURE_LUT)||!a5_lut_supported()||!a5_lut_active().id){
        /* Clear before setters: a nested native signal cannot hide twice. */
        if(owned_lut_hud_handler)set_enabled(owned_lut_hud_handler,0);
        hud_shown=0;hud_visible(owned_lut_hud,0);hud_visible(owned_lut_hud_shadow,0);
        gui_trace_action("hud_blocked","hud_hidden",&trace_hud_action_ns,0);
    }
}
static int lut_hud_menu_transition(void) {
    static void *old_owner;static int old_menu=-1,old_dialog=-1;
    void *owner;int menu,dialog;lut_hud_menu_counts(&owner,&menu,&dialog);
    int changed=owner!=old_owner||menu!=old_menu||dialog!=old_dialog;
    old_owner=owner;old_menu=menu;old_dialog=dialog;return changed;
}
static void refresh_lut_hud(void) {
    if(!owned_lut_hud||!owned_lut_hud_shadow||!hud_visible)return;
    A5LutSetting active=a5_lut_active();A5CatalogEntry entry;
    void *layer=current_menu_layer();void *app=layer?*(void**)((char*)layer+0x188):NULL;
    int menu=app?*(int32_t*)((char*)app+0x4c8c):0;
    int dialog=app?*(int32_t*)((char*)app+0x4c88):0;
    Slot r=get_bounds(owned_page);
    int w=(int32_t)(uintptr_t)r.b-(int32_t)(uintptr_t)r.a;
    int h=(int32_t)((uintptr_t)r.b>>32)-(int32_t)((uintptr_t)r.a>>32);
    int show=gui_photo_mode()&&a5_photo_feature(A5_FEATURE_LUT)&&a5_lut_supported()&&active.id&&active.strength&&
             menu==0&&dialog==0&&w>=200&&w<=2048&&h>=128&&h<=2048&&
             a5_catalog_lookup(active.id,&entry);
    if(!show){
        if(hud_shown){
            hud_shown=0;
            if(owned_lut_hud_handler)set_enabled(owned_lut_hud_handler,0);
            hud_visible(owned_lut_hud,0);hud_visible(owned_lut_hud_shadow,0);
            gui_trace_action("refresh_lut_hud","hud_hidden",&trace_hud_action_ns,0);
        }
        return;
    }
    uint64_t generation=a5_catalog_generation();
    if(hud_font_generation!=generation||(!a5_lut_menu_font_get(32)&&!a5_lut_menu_font_get(20))){
        A5LutMenuContext context={A5_LUT_MENU_PHOTO,0};
        static const char *const extra[]={"10％","20％","30％","40％","50％","60％","70％","80％","90％","100％"};
        /* Do not change an open native model: the early menu test above is
         * essential. This only refreshes host-owned labels/font snapshots. */
        if(!catalog_rows_refresh(&context)||!a5_lut_menu_font_prepare(catalog_labels,catalog_count,extra,10))return;
        hud_font_generation=generation;
    }
    void *font=a5_lut_menu_font_get(32);
    if(!font)font=a5_lut_menu_font_get(20);
    if(!font)return;
    if(!hud_shown||hud_last_id!=active.id||strcmp(hud_last_name,entry.name)||hud_last_w!=w||hud_last_h!=h){
        /* Keep the top/right edge gesture lanes clear. The label's 40px
         * rectangle is also its touch target, independent of name length. */
        int right=w-22,left=right-300;if(left<22)left=22;
        hud_bounds(owned_lut_hud_shadow,pack_point(left+1,59),pack_point(right+1,99));
        hud_bounds(owned_lut_hud,pack_point(left,58),pack_point(right,98));
        hud_font(owned_lut_hud_shadow,font);hud_font(owned_lut_hud,font);
        hud_string(owned_lut_hud_shadow,menu_new_utf8(entry.name));
        hud_string(owned_lut_hud,menu_new_utf8(entry.name));
        hud_visible(owned_lut_hud_shadow,1);hud_visible(owned_lut_hud,1);
        snprintf(hud_last_name,sizeof(hud_last_name),"%s",entry.name);
        hud_last_id=active.id;hud_last_w=w;hud_last_h=h;hud_shown=1;
        gui_trace_action("refresh_lut_hud","hud_visible",&trace_hud_action_ns,0);
        gui_log("LUT_HUD id=%u name=%s bounds=%d,58,%d,98 font=%u",active.id,entry.name,left,right,
                font==a5_lut_menu_font_get(32)?32U:20U);
    }
    if(owned_lut_hud_handler)
        set_enabled(owned_lut_hud_handler,(uint8_t)(menu_native_ready&&show_menu&&app&&
                    *(void**)((char*)layer+0xb8)==NULL&&
                    sync_touch_rect_for(owned_lut_hud,owned_lut_hud_handler,&hud_touch_bounds,"lut-hud")));
}

static void refresh_ui(int force) {
    if (!gui_ready || !on_ui_thread() || in_hook) return;
    if (!gui_power_allows("refresh_ui")) return;
    uint64_t now=now_ns(); if (!force && now-last_refresh_ns<250000000ULL) return;
    last_refresh_ns=now; in_hook=1;
    if(!camera_object&&get_auto_object&&active_profile){
        void *a=*(void**)((char*)gui_base+active_profile->auto_a);
        void *b=*(void**)((char*)gui_base+active_profile->auto_b);
        camera_object=get_auto_object(a,b);
        if(camera_object)lock_object(camera_object);
    }
    int photo=gui_photo_mode();
    if(!photo&&!photo_ui_active){in_hook=0;return;}
    photo_ui_active=photo;
    int eligible=gui_photo_zoom(), zoom=eligible?a5_zoom():1;
    A5PhotoCrop aspect=eligible?a5_photo_aspect():A5_PHOTO_FULL;
    if(camera_object&&eligible&&!support_forced){
        support_forced=1;set_dzoom_support(camera_object,1);
        gui_log("GUI_SUPPORT forced=1 camera=%p",camera_object);
    }else if(camera_object&&!eligible&&support_forced){
        support_forced=0;update_dzoom_support(camera_object);
        gui_log("GUI_SUPPORT restored camera=%p",camera_object);
    }
    int inside=eligible&&owned_handler?sync_touch_rect():0;
    if(owned_handler)set_enabled(owned_handler,(uint8_t)(eligible&&inside&&aspect==A5_PHOTO_FULL));
    /* Unlike the zoom state, the photo-LUT setting may change independently.
     * Refresh it before the zoom fast path and show its explicit SINGLE scope
     * outside the supported single-photo profile. */
    if(photo){
        refresh_lut_controls();
        refresh_lut_hud();
    }else{
        hide_lut_hud_if_blocked();
        gui_log("PHOTO_GUI_IDLE");
    }
    if(!force&&eligible==last_eligible&&zoom==last_zoom&&aspect==last_aspect)goto quiet;
    last_eligible=eligible;last_zoom=zoom;
    last_aspect=aspect;
    if (!owned_icon) goto out;
    if (!eligible) {
        /* Restore stock ratio/gating rather than leaving our text above another
         * mode's UI. The stock slot's callback is intentionally still present. */
        if (stock_icon_update) {
            stock_icon_update(owned_icon);
            gui_trace_action("refresh_ui","stock_icon_update",&trace_icon_action_ns,0);
        }
        goto out;
    }
    if(aspect!=A5_PHOTO_FULL){group_visible(owned_icon,0);goto out;}
    group_visible(owned_icon,1); frame_visible((char *)owned_icon+0xa8,1);
    group_visible((char*)owned_icon+0x140,1);
    set_string((char *)owned_icon+0x140,new_string(zoom==2?"2x":"1x"));
    gui_trace_action("refresh_ui","icon_visible_and_label",&trace_icon_action_ns,0);
out:
    gui_log("GUI_REFRESH page=%p icon=%p handler=%p zoom=%d eligible=%d",owned_page,owned_icon,owned_handler,zoom,eligible);
quiet:
    in_hook=0;
}

static int write_zoom_atomically(int zoom) {
    char tmp[128];
    snprintf(tmp,sizeof(tmp),A5_RUN "/.gui-zoom-%ld-%llu",(long)syscall(SYS_gettid),(unsigned long long)now_ns());
    int fd=open(tmp,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0) return 0;
    const char *value=zoom==2?"2\n":"1\n";
    int ok=write(fd,value,2)==2;
    if(ok&&fsync(fd))ok=0;
    if(close(fd))ok=0;
    if(ok&&rename(tmp,A5_ZOOM))ok=0;
    if(!ok) { int saved=errno;unlink(tmp); errno=saved; }
    return ok;
}

static void own_toggle(void *object) {
    (void)object;
    if (!gui_ready || !on_ui_thread() || in_hook || !gui_photo_zoom() || !gui_power_allows("zoom_toggle") || access(A5_JOB,F_OK)==0) { gui_log("GUI_TOGGLE_REJECT inactive_or_busy"); return; }
    if(a5_photo_aspect()!=A5_PHOTO_FULL)return;
    /* CaptureInProgress remains true for the entire stock capture sequence,
     * including the gaps between Burst frames.  Do not infer this from a GUI
     * object offset: use the native Archway pure getter and fail closed if
     * this binary does not export it. */
    if (!camera_object || !get_capture_in_progress) {
        gui_log("GUI_TOGGLE_REJECT capture_state_unavailable camera=%p getter=%p",camera_object,(void *)get_capture_in_progress);
        return;
    }
    if (get_capture_in_progress(camera_object)) {
        gui_log("GUI_TOGGLE_REJECT capture_in_progress");
        return;
    }
    int from=a5_zoom(), to=from==2?1:2;
    int ok=write_zoom_atomically(to);
    gui_log("GUI_TOGGLE slot=%p page=%p from=%d to=%d ok=%d",owned_handler,owned_page,from,to,ok);
    refresh_ui(1);
}

static void own_lut_name_toggle(void *object) {
    (void)object;
    if (!gui_ready || !on_ui_thread() || in_hook || !gui_power_allows("lut_name_toggle") || lut_busy_or_unavailable("NAME")) return;
    A5LutSetting before;
    if (!lut_selected_strict(&before)) { gui_log("LUT_NAME_REJECT invalid_or_missing_getter"); return; }
    A5LutMenuContext context={A5_LUT_MENU_PHOTO,0};
    if(!catalog_rows_refresh(&context)){gui_log("LUT_NAME_REJECT catalog_unavailable");return;}
    unsigned next=catalog_ids[(catalog_index_for_id(before.id)+1U)%catalog_count];
    int ok=a5_lut_write(next,before.strength);
    A5LutSetting after={0,0}; int read_ok=lut_selected_strict(&after);
    if (!ok || !read_ok || after.id!=next || after.strength!=before.strength)
        gui_log("LUT_NAME_WRITE_FAIL before=%u/%u next=%u ok=%d after=%u/%u",before.id,before.strength,next,ok,after.id,after.strength);
    else
        gui_log("LUT_NAME_WRITE_OK before=%u/%u after=%u/%u",before.id,before.strength,after.id,after.strength);
    refresh_ui(1);
}

static void own_lut_strength_toggle(void *object) {
    (void)object;
    if (!gui_ready || !on_ui_thread() || in_hook || !gui_power_allows("lut_strength_toggle") || lut_busy_or_unavailable("STRENGTH")) return;
    A5LutSetting before;
    if (!lut_selected_strict(&before)) { gui_log("LUT_STRENGTH_REJECT invalid_or_missing_getter"); return; }
    unsigned next=before.strength==100?10:before.strength+10;
    int ok=a5_lut_write(before.id,next);
    A5LutSetting after={0,0}; int read_ok=lut_selected_strict(&after);
    if (!ok || !read_ok || after.id!=before.id || after.strength!=next)
        gui_log("LUT_STRENGTH_WRITE_FAIL before=%u/%u next=%u ok=%d after=%u/%u",before.id,before.strength,next,ok,after.id,after.strength);
    else
        gui_log("LUT_STRENGTH_WRITE_OK before=%u/%u after=%u/%u",before.id,before.strength,after.id,after.strength);
    refresh_ui(1);
}

static void lut_entry_label(void *entry) {
    if(!entry || entry!=lut_entry || !advanced_format||!gui_power_allows("lut_entry_label"))return;
    /* Native DynamicTextBtn disables touch when its stock business model is
     * NULL. Our entry intentionally has no such model; its own slot and
     * eligibility must drive only this embedded handler. */
    A5LutMenuContext context=lut_context_current();
    int allowed=!lut_context_busy_or_unavailable(&context,"ENTRY");
    set_enabled((char*)entry+0x1038,(uint8_t)allowed);
    static void *last_entry;static unsigned last_id=99,last_strength=99,last_source=99,last_profile=99;static int last_supported=-1;
    A5LutSetting value={0,60};int valid=lut_context_selected_strict(&context,&value),supported=lut_context_supported(&context);
    if(last_entry==entry&&last_id==value.id&&last_strength==value.strength&&last_source==context.source&&last_profile==context.profile&&last_supported==supported)return;
    last_entry=entry;last_id=value.id;last_strength=value.strength;last_source=context.source;last_profile=context.profile;last_supported=supported;
    if(catalog_scan_pending&&catalog_scan_entry==entry){catalog_entry_state();return;}
    /* The panel cell has a fixed narrow value slot.  Do not put a potentially
     * long Unicode catalog name there; the full UTF-8 name lives in the list. */
    char text[32];snprintf(text,sizeof(text),"%s %u％",value.id?"ON":"OFF",value.strength);
    const char *title=context.source==A5_LUT_MENU_VIDEO?"VIDEO LUT":"LUT";
    const char *detail=supported&&valid?text:(context.source==A5_LUT_MENU_VIDEO?"UNSUPPORTED":"SINGLE");
    advanced_format((char*)entry+0x5a8,menu_new_utf8(title));
    advanced_format((char*)entry+0xaa0,menu_new_utf8(detail));
}
static void lut_entry_update(void *entry,uint32_t flags) {
    int previous=in_hook;in_hook=1;
    if(stock_entry_update)stock_entry_update(entry,flags);
    /* Preserve the OEM update above, but never repaint our independent
     * strings or touch capability while its page is in a stopped transition. */
    if(!gui_power_allows("lut_entry_update")){in_hook=previous;return;}
    /* A native redraw can overwrite the two strings. Force our independent
     * label after its view-state update without touching any original entry. */
    if(entry==lut_entry && advanced_format) {
        if(catalog_scan_pending&&catalog_scan_entry==entry){catalog_entry_state();in_hook=previous;return;}
        A5LutMenuContext context=lut_context_current();A5LutSetting value={0,60};
        int valid=lut_context_selected_strict(&context,&value),supported=lut_context_supported(&context);char text[32];snprintf(text,sizeof(text),"%s %u％",value.id?"ON":"OFF",value.strength);
        advanced_format((char*)entry+0x5a8,menu_new_utf8(context.source==A5_LUT_MENU_VIDEO?"VIDEO LUT":"LUT"));
        advanced_format((char*)entry+0xaa0,menu_new_utf8(supported&&valid?text:(context.source==A5_LUT_MENU_VIDEO?"UNSUPPORTED":"SINGLE")));
        int allowed=!lut_context_busy_or_unavailable(&context,"ENTRY");
        set_enabled((char*)entry+0x1038,(uint8_t)allowed);
    }
    in_hook=previous;
}
static int ensure_lut_menu(const A5LutMenuContext *context) {
    if(!menu_native_ready||!lut_context_supported(context)||!catalog_rows_refresh(context))return 0;
    /* Catalog refresh is the authority for the generation.  Start the
     * diagnostic window only after it, so first-render and scroll carry the
     * actual snapshot generation rather than the previous/default value. */
    a5_lut_menu_font_begin_session(catalog_generation);
    /* EwParseFlowString turns ASCII '%' into invisible U+FEFF.  U+FF05 is
     * the visible Unicode percent sign; only the caption changes, never
     * the numeric values or the LUT strength mapping. */
    static const char *const photo_strengths[]={"10％","20％","30％","40％","50％","60％","70％","80％","90％","100％"};
    static const char *const video_strengths[]={"20％","40％","60％","80％","100％"};
    const char *const *strengths=context->source==A5_LUT_MENU_PHOTO?photo_strengths:video_strengths;
    uint32_t strength_count=lut_menu_strength_count(context);
    /* Both SmartList columns use the same sparse resolver font.  Include the
     * right-side percentage labels so missing ASCII digits/'%' are cloned
     * before native rows are created; failure stays presentation-only. */
    if(!a5_lut_menu_font_prepare(catalog_labels,catalog_count,strengths,strength_count))
        gui_log("LUT_FONT_FALLBACK generation=%llu",(unsigned long long)catalog_generation);
    A5PhotoLutMenuApi a={.new_object=new_object,.new_string=menu_new_utf8,
        .set_int_vessel=menu_set_int_vessel,.set_str_vessel=menu_set_str_vessel,
        .set_int_len=menu_set_int_len,.set_str_len=menu_set_str_len,.set_int=menu_set_int,.set_string=menu_set_string,
        .bind_left=menu_bind_left,.bind_right=menu_bind_right,.bind_switch=menu_bind_switch,
        .lock_object=lock_object,.unlock_object=unlock_object,.group_visible=group_visible,.group_enabled=group_enabled,
        .group_add=group_add,.group_remove=group_remove,
        .set_left_caption=switch_left_caption,.set_right_caption=switch_right_caption,.set_switch_mode=switch_mode,
        .set_mode_slot=switch_slot,.new_slot=menu_slot,
        .enum_class=enum_option_class,.enum_parent=enum_option_parent_class,.int_class=int_option_list100_class,
        .str_class=str_option_list100_class,.page_class=universal_list_page_class,.capacity=100,.can_write=lut_menu_can_write};
    A5PhotoLutPageDescriptor d={.title=context->source==A5_LUT_MENU_VIDEO?"VIDEO LUT":"PHOTO LUT",.left=catalog_labels,.right=strengths,.left_count=catalog_count,.right_count=strength_count,
        .get_left=lut_menu_get_id,.get_right=lut_menu_get_strength,.get_enabled=lut_menu_get_enabled,
        .set_left=lut_menu_set_id,.set_right=lut_menu_set_strength,.set_enabled=lut_menu_set_enabled,.context=(void*)context};
    if(a5_photo_lut_menu_page())return a5_photo_lut_menu_update(&d)&&a5_photo_lut_menu_prepare();
    return a5_photo_lut_menu_init(&a,&d) && a5_photo_lut_menu_prepare();
}

static void catalog_entry_state(void) {
    if(!lut_entry||!advanced_format)return;
    A5LutMenuContext context=catalog_scan_pending?open_lut_context:(A5LutMenuContext){A5_LUT_MENU_PHOTO,0};
    const char *detail=catalog_scan_pending?"LOADING":(catalog_scan_timed_out?"PREVIOUS":context.source==A5_LUT_MENU_VIDEO?"VIDEO LUT":"PHOTO LUT");
    advanced_format((char*)lut_entry+0x5a8,menu_new_utf8(context.source==A5_LUT_MENU_VIDEO?"VIDEO LUT":"LUT"));
    advanced_format((char*)lut_entry+0xaa0,menu_new_utf8(detail));
}

static void show_catalog_menu(void *entry,const char *reason) {
    if(entry!=lut_entry||!gui_ready||!on_ui_thread()||!gui_power_allows("show_catalog_menu")||!show_menu||lut_context_busy_or_unavailable(&open_lut_context,"OPEN"))return;
    void *layer=find_menu_layer(entry);
    if(!layer||*(void**)layer!=menu_layer_class){gui_log("LUT_MENU_RELEASE_REJECT no_layer");return;}
    if(lut_page_is_current()) { a5_lut_menu_font_set_active(1);gui_log("LUT_MENU_SHOW_SKIP current layer=%p page=%p",lut_menu_layer,lut_menu_page);return; }
    if(!lut_entry_is_current(entry)){gui_log("LUT_MENU_RELEASE_REJECT stale_parent");return;}
    int previous=in_hook;in_hook=1;
    lut_font_build_depth++;
    /* Rebinding an existing page can also create rows, before ShowMenu. */
    a5_lut_menu_font_set_active(1);int ready=ensure_lut_menu(&open_lut_context);
    if(!ready){lut_font_build_depth--;a5_lut_menu_font_set_active(lut_font_scope());gui_log("LUT_MENU_DISABLED catalog_or_native_model_failed reason=%s",reason);in_hook=previous;return;}
    /* Native row creation happens under ShowMenu.  Let its normal resource
     * resolver receive the immutable catalog font; never overwrite rows later. */
    a5_lut_menu_font_set_active(1);
    void *page=a5_photo_lut_menu_page();Slot hide;memcpy(&hide,(char*)entry+0x190,sizeof(hide));
    remember_parameter_parent(lut_entry_panel,layer);
    /* Match native DynamicTextBtn_OnRelease exactly: one HideSlot signal,
     * copy ReturnSlot, then one ShowMenu. Never hide the parent a second time. */
    if(real_signal)real_signal(hide,entry);
    memcpy((char*)page+0xf8,(char*)entry+0x1a0,sizeof(Slot));
    show_menu(layer,page);
    lut_menu_layer=layer;lut_menu_page=page;
    schedule_lut_redraw();
    lut_font_build_depth--;a5_lut_menu_font_set_active(lut_font_scope());in_hook=previous;
    gui_log("LUT_MENU_SHOW entry=%p layer=%p page=%p rows=%u generation=%llu reason=%s",entry,layer,page,catalog_count,(unsigned long long)catalog_generation,reason);
}

static void own_lut_hud_release(void *liveview) {
    A5LutMenuContext context={A5_LUT_MENU_PHOTO,0};
    A5LutSetting selected={0,0};
    if(!a5_photo_feature(A5_FEATURE_LUT_QUICK_SWITCH)||liveview!=owned_page||!hud_shown||!gui_ready||!on_ui_thread()||in_hook||
       !show_menu||!gui_power_allows("lut_hud_release")||!diagnostics_settings_can_open()||
       lut_context_busy_or_unavailable(&context,"HUD_OPEN")||
       !lut_context_selected_strict(&context,&selected)||!selected.id)return;

    void *layer=current_menu_layer();
    open_lut_context=context;
    in_hook=1;
    lut_font_build_depth++;
    a5_lut_menu_font_set_active(1);
    if(ensure_lut_menu(&open_lut_context)){
        void *page=a5_photo_lut_menu_page();
        /* ShowMenu installs the native exit/count callback. A top-level
         * entry has no parameter parent or ReturnSlot to call on exit. */
        memset((char*)page+0xf8,0,sizeof(Slot));
        show_menu(layer,page);
        lut_menu_layer=layer;lut_menu_page=page;
        schedule_lut_redraw();
        gui_log("LUT_MENU_SHOW source=hud rows=%u generation=%llu",catalog_count,
                (unsigned long long)catalog_generation);
    }
    lut_font_build_depth--;
    a5_lut_menu_font_set_active(lut_font_scope());
    in_hook=0;
}

/* Scan requests never parse a directory on the GUI thread.  The next GUI
 * signal is our bounded wait/poll point; an old, valid binary snapshot remains
 * usable after timeout and a cancelled panel cannot open later. */
static void poll_catalog_scan(void) {
    if(!catalog_scan_pending||!on_ui_thread())return;
    if(catalog_scan_entry!=lut_entry||lut_entry_panel!=captured_panel||catalog_scan_layer!=find_menu_layer(catalog_scan_entry)||!lut_entry_is_current(catalog_scan_entry)||
       menu_parent_page(catalog_scan_entry,catalog_scan_layer)!=catalog_scan_parent_page||
       get_bounds(lut_entry_panel).a!=catalog_scan_panel_bounds.a||get_bounds(lut_entry_panel).b!=catalog_scan_panel_bounds.b){
        clear_catalog_scan("epoch_changed");return;
    }
    uint32_t visible=0,invalid=0;
    if(a5_catalog_scan_complete(catalog_scan_token,&visible,&invalid)){
        void *entry=catalog_scan_entry;catalog_scan_pending=0;catalog_scan_entry=NULL;catalog_scan_layer=NULL;catalog_scan_parent_page=NULL;catalog_scan_timed_out=0;lut_entry_label(entry);
        gui_log("LUT_SCAN_COMPLETE token=%llu visible=%u invalid=%u",(unsigned long long)catalog_scan_token,visible,invalid);
        show_catalog_menu(entry,"fresh");return;
    }
    if(now_ns()<catalog_scan_deadline)return;
    void *entry=catalog_scan_entry;catalog_scan_pending=0;catalog_scan_entry=NULL;catalog_scan_layer=NULL;catalog_scan_parent_page=NULL;catalog_scan_timed_out=1;catalog_entry_state();
    gui_log("LUT_SCAN_TIMEOUT token=%llu using_previous_snapshot",(unsigned long long)catalog_scan_token);
    show_catalog_menu(entry,"previous-timeout");
}
static void own_lut_menu_release(void *entry) {
    A5LutMenuContext context=lut_context_current();
    if(entry!=lut_entry||!gui_ready||!on_ui_thread()||!gui_power_allows("lut_menu_release")||lut_context_busy_or_unavailable(&context,"OPEN"))return;
    if(lut_page_is_current()){a5_lut_menu_font_set_active(1);gui_log("LUT_MENU_RELEASE_SKIP current");return;}
    if(!lut_entry_is_current(entry)){gui_log("LUT_MENU_RELEASE_REJECT stale_parent");return;}
    /* A closed page gets a fresh filtered snapshot.  The immutable context is
     * then passed through every descriptor callback until this page closes. */
    open_lut_context=context;
    if(context.source==A5_LUT_MENU_VIDEO) {
        catalog_scan_pending=0;catalog_scan_entry=NULL;catalog_scan_layer=NULL;catalog_scan_parent_page=NULL;catalog_scan_timed_out=0;
        show_catalog_menu(entry,"video-fresh");return;
    }
    uint64_t token=0;
    if(!a5_catalog_request_scan(&token)) { gui_log("LUT_SCAN_REQUEST_FAIL using_previous_snapshot");catalog_scan_timed_out=1;catalog_entry_state();show_catalog_menu(entry,"request-failed");return; }
    catalog_scan_token=token;catalog_scan_deadline=now_ns()+8000000000ULL;catalog_scan_pending=1;catalog_scan_timed_out=0;catalog_scan_entry=entry;
    catalog_scan_layer=find_menu_layer(entry);catalog_scan_parent_page=menu_parent_page(entry,catalog_scan_layer);catalog_scan_panel_bounds=get_bounds(lut_entry_panel);
    catalog_entry_state();gui_log("LUT_SCAN_REQUEST token=%llu",(unsigned long long)token);
}
/* Tear down only the object owned by this hook. Native panels can rebuild
 * their stock vector in place when video/photo mode changes, so the same
 * panel pointer does not imply the prior count/index remains valid. */
static void clear_lut_entry_ownership(void *panel) {
    if(!lut_entry||!panel)return;
    restore_lut_scroll_extent(panel);
    void **items=(void**)((char*)panel+0x1f0);uint32_t *count=(uint32_t*)((char*)panel+0x2468);
    if(lut_entry_index<PANEL_ITEM_CAPACITY&&items[lut_entry_index]==lut_entry) {
        items[lut_entry_index]=NULL;
        if(*count==lut_entry_original_count+1)*count=lut_entry_original_count;
    }
    if(*(void**)((char*)lut_entry+0x30)==panel)group_remove(panel,lut_entry);
    unlock_object(lut_entry);lut_entry=NULL;lut_entry_index=lut_entry_original_count=0;
}
/* Internal calls in the main executable use direct BL. Capture a real Panel
 * in its external EwNewSlot registrations, then integrate after native work
 * returns through EwSignal. No interposition of a main-executable method. */
static void install_lut_menu_entry(void) {
    if(!captured_panel || !gui_ready || !on_ui_thread() || in_hook || !gui_power_allows("install_lut_menu") || !menu_native_ready || !stock_show_buttons || !advanced_format)return;
    void *panel=captured_panel;
    if(lut_page_is_current()){a5_lut_menu_font_set_active(1);return;}
    if(!panel_effectively_visible(panel))return;
    if(*(void**)panel!=image_setting_panel_class || *(void**)((char*)panel+0x18)!=image_setting_panel_class)return;
    /* Remember the native parameter parent before any child opens, including
     * Exposure/WB. Their ReturnSlot also leaves MenuLayer.SubPage NULL. */
    remember_parameter_parent(panel,find_menu_layer(panel));
    if(panel!=lut_entry_panel) {
        a5_lut_menu_font_set_active(0);
        if(catalog_scan_pending)clear_catalog_scan("panel_replaced");
        int previous=in_hook;in_hook=1;void *old_panel=lut_entry_panel;
        if(lut_entry&&lut_entry_panel)clear_lut_entry_ownership(lut_entry_panel);
        lut_entry_panel=panel;
        if(old_panel)unlock_object(old_panel);
        in_hook=previous;
    }
    void **items=(void**)((char*)panel+0x1f0);uint32_t *count=(uint32_t*)((char*)panel+0x2468);
    A5LutMenuContext entry_context=lut_context_current();
    if(entry_context.source==A5_LUT_MENU_NONE) {
        a5_lut_menu_font_set_active(0);
        int previous=in_hook;in_hook=1;
        if(lut_entry)clear_lut_entry_ownership(panel);
        in_hook=previous;
        return;
    }
    if(lut_entry && lut_entry_index<PANEL_ITEM_CAPACITY && items[lut_entry_index]==lut_entry && *count==lut_entry_original_count+1){
        /* Stock rebuilds can retain the array slot but detach our dynamic
         * child. CoreOutline only sees owned/embedded children, so restore
         * the typed parent relation once the native panel is visible. */
        if(*(void**)((char*)lut_entry+0x30)!=panel && group_get_visible&&group_get_visible(panel)) {
            group_add(panel,lut_entry,0);gui_log("LUT_MENU_ENTRY_REATTACH panel=%p entry=%p slot=%u",panel,lut_entry,lut_entry_index);
        }
        if(group_get_visible&&group_get_visible(panel))extend_lut_scroll_extent(panel);
        lut_entry_label(lut_entry);return;
    }
    /* Same panel, but stock count/slot changed (e.g. video six -> photo
     * three): discard stale ownership before adopting the new stock count. */
    if(lut_entry)clear_lut_entry_ownership(panel);
    uint32_t original=*count;
    if(original<3||original>=PANEL_ITEM_CAPACITY||items[original])return;
    for(uint32_t i=0;i<original;i++)if(!items[i])return;
    /* Native entry constructors initially all have the same default rect.
     * Wait for a proven stock layout.  Photo has two observed variants:
     * a 2x2 grid (landscape) and a 3-row single column (rotated rear UI).
     * Never synthesize a fourth rect for any other three-item arrangement. */
    Slot panel_bounds=get_bounds(panel),first=get_bounds(items[0]),second=get_bounds(items[1]),third=get_bounds(items[2]);
    int pw=(int32_t)(uintptr_t)panel_bounds.b-(int32_t)(uintptr_t)panel_bounds.a;
    int ph=(int32_t)((uintptr_t)panel_bounds.b>>32)-(int32_t)((uintptr_t)panel_bounds.a>>32);
    int fl=(int32_t)(uintptr_t)first.a,ft=(int32_t)((uintptr_t)first.a>>32),fr=(int32_t)(uintptr_t)first.b,fb=(int32_t)((uintptr_t)first.b>>32);
    int sl=(int32_t)(uintptr_t)second.a,st=(int32_t)((uintptr_t)second.a>>32),sr=(int32_t)(uintptr_t)second.b,sb=(int32_t)((uintptr_t)second.b>>32);
    int tl=(int32_t)(uintptr_t)third.a,tt=(int32_t)((uintptr_t)third.a>>32),tr=(int32_t)(uintptr_t)third.b,tb=(int32_t)((uintptr_t)third.b>>32);
    const char *layout_type="stock";int new_l=0,new_t=0,new_r=0,new_b=0,manual_rect=0;
    if(pw<=0||ph<=0||fl<0||ft<0||fr<=fl||fb<=ft||fr>pw||sl<0||st<0||sr<=sl||sb<=st||sr>pw||tl<0||tt<0||tr<=tl||tb<=tt||tr>pw){
        gui_log("LUT_MENU_ENTRY_REJECT native_bounds count=%u panel=%d,%d first=%d,%d,%d,%d second=%d,%d,%d,%d third=%d,%d,%d,%d",original,pw,ph,fl,ft,fr,fb,sl,st,sr,sb,tl,tt,tr,tb);return;
    }
    if(original==3) {
        if(ft==st&&fb==sb&&fl==tl&&fr==tr&&sl>fl&&sr>sl&&tt>ft&&tb>tt) {
            layout_type="photo-grid-2x2";new_l=sl;new_r=sr;new_t=tt;new_b=tb;manual_rect=1;
        } else if(fl==sl&&fl==tl&&fr==sr&&fr==tr&&fb-ft==sb-st&&fb-ft==tb-tt&&
                  st-ft>0&&tt-st==st-ft) {
            int pitch=st-ft;layout_type="photo-column-3x1";new_l=tl;new_r=tr;new_t=tt+pitch;new_b=tb+pitch;manual_rect=1;
        } else {
            gui_log("LUT_MENU_ENTRY_REJECT unknown_photo_layout panel=%d,%d first=%d,%d,%d,%d second=%d,%d,%d,%d third=%d,%d,%d,%d",pw,ph,fl,ft,fr,fb,sl,st,sr,sb,tl,tt,tr,tb);return;
        }
    }
    int previous=in_hook;in_hook=1;
    if(!lut_entry) {
        creating_lut_entry=1;void *entry=new_object(dynamic_text_btn_class,NULL);creating_lut_entry=0;
        if(!entry){gui_log("LUT_MENU_ENTRY_FAIL construct");in_hook=previous;return;}
        lock_object(entry);lut_entry=entry;lut_entry_index=original;lut_entry_original_count=original;
        Slot hide=real_new_slot(panel,panel_hide),show=real_new_slot(panel,panel_show);
        memcpy((char*)entry+0x190,&hide,sizeof(hide));memcpy((char*)entry+0x1a0,&show,sizeof(show));
        memcpy(entry_dispatch,*(void**)entry,sizeof(entry_dispatch));
        stock_entry_update=(void(*)(void*,uint32_t))entry_dispatch[30];
        entry_dispatch[30]=(uintptr_t)lut_entry_update;*(void**)entry=entry_dispatch;
    }
    /* Video and pre-existing four-item layouts retain stock placement. */
    if(manual_rect)set_bounds(lut_entry,pack_point(new_l,new_t),pack_point(new_r,new_b));
    /* The array is not the outline membership. Establish the normal typed
     * CoreGroup child link before ShowButtons computes native content range. */
    if(*(void**)((char*)lut_entry+0x30)!=panel)group_add(panel,lut_entry,0);
    items[lut_entry_index]=lut_entry;*count=original+1;stock_show_buttons(panel);
    Slot bounds=get_bounds(lut_entry);panel_bounds=get_bounds(panel);
    int bl=(int32_t)(uintptr_t)bounds.a,bt=(int32_t)((uintptr_t)bounds.a>>32),br=(int32_t)(uintptr_t)bounds.b,bb=(int32_t)((uintptr_t)bounds.b>>32);
    pw=(int32_t)(uintptr_t)panel_bounds.b-(int32_t)(uintptr_t)panel_bounds.a;ph=(int32_t)((uintptr_t)panel_bounds.b>>32)-(int32_t)((uintptr_t)panel_bounds.a>>32);
    /* A six-item video panel is allowed to scroll beyond its viewport.  Validate
     * against the actual current viewport horizontally; no fixed 712x400 gate. */
    if(br<=bl||bb<=bt||bl<0||bt<0||br>pw||pw<=0||ph<=0){void *bad=lut_entry;items[lut_entry_index]=NULL;*count=original;if(*(void**)((char*)bad+0x30)==panel)group_remove(panel,bad);unlock_object(bad);lut_entry=NULL;lut_entry_index=lut_entry_original_count=0;gui_log("LUT_MENU_ENTRY_REJECT bad_content layout=%s original=%u rect=%d,%d,%d,%d panel=%d,%d",layout_type,original,bl,bt,br,bb,pw,ph);in_hook=previous;return;}
    lut_entry_label(lut_entry);in_hook=previous;
    gui_log("LUT_MENU_ENTRY_ADDED panel=%p entry=%p layout=%s original=%u slot=%u rect=%d,%d,%d,%d panel=%d,%d",panel,lut_entry,layout_type,original,lut_entry_index,bl,bt,br,bb,pw,ph);
}

static void icon_update_wrapper(void *icon) {
    if (stock_icon_update) stock_icon_update(icon);
    refresh_ui(1);
}

static void install_page(void) {
    if (!candidate_page || !new_object || !real_new_slot) return;
    /* Both whitelisted Page Init implementations embed the icon at +cfd8.
     * Validate its actual parent before adopting it; never pair independent
     * show/icon callback candidates from different page generations. */
    void *icon=(char*)candidate_page+0xcfd8;
    if(*(void**)((char*)icon+0x30)!=candidate_page)return;
    candidate_icon=icon;
    if (candidate_page==owned_page && candidate_icon==owned_icon) return;
    void *previous=owned_page;
    if(owned_page&&group_remove){
        in_hook=1;
        if(owned_handler)group_remove(owned_page,owned_handler);
        if(owned_lut_name_handler)group_remove(owned_page,owned_lut_name_handler);
        if(owned_lut_strength_handler)group_remove(owned_page,owned_lut_strength_handler);
        if(owned_lut_name)group_remove(owned_page,owned_lut_name);
        if(owned_lut_strength)group_remove(owned_page,owned_lut_strength);
        if(owned_lut_hud)group_remove(owned_page,owned_lut_hud);
        if(owned_lut_hud_shadow)group_remove(owned_page,owned_lut_hud_shadow);
        if(owned_lut_hud_handler)group_remove(owned_page,owned_lut_hud_handler);
        in_hook=0;
    }
    owned_page=candidate_page; owned_icon=candidate_icon; owned_handler=NULL;
    owned_lut_name=owned_lut_strength=owned_lut_name_handler=owned_lut_strength_handler=NULL;
    owned_lut_hud=owned_lut_hud_shadow=owned_lut_hud_handler=NULL;
    hud_touch_bounds=(Slot){0,0};hud_shown=0;hud_last_name[0]=0;
    hud_last_id=0;hud_last_w=hud_last_h=0;hud_font_generation=0;
    last_eligible=last_zoom=-1;last_bounds=(Slot){0,0};
    last_lut_name_bounds=last_lut_strength_bounds=(Slot){0,0};
    /* The new page was locked when its show slot was captured. */
    in_hook=1;
    void *handler=NULL;
    Slot slot={0};
    if(a5_photo_feature(A5_FEATURE_ZOOM)) {
        handler=new_object(touch_handler_class,NULL);
        if (!handler) { gui_log("GUI_PAGE_FAIL page=%p reason=new_handler",owned_page);in_hook=0;if(previous&&previous!=owned_page)unlock_object(previous);a5_disarm();return; }
        slot=real_new_slot(owned_page,own_toggle);
        memcpy((char *)handler+0xb0,&slot,sizeof(slot));
        set_enabled(handler,0);
        group_add(owned_page,handler,0); /* bounds and icon share page coordinates */
        owned_handler=handler;
    }
    if(a5_photo_feature(A5_FEATURE_LUT_QUICK_SWITCH)&&
       hud_text_class&&hud_string&&hud_font&&hud_visible&&hud_color&&hud_alignment&&hud_bounds&&hud_wrap){
        owned_lut_hud_shadow=new_object(hud_text_class,NULL);
        owned_lut_hud=new_object(hud_text_class,NULL);
        if(owned_lut_hud_shadow&&owned_lut_hud){
            hud_color(owned_lut_hud_shadow,0xff000000U);hud_color(owned_lut_hud,0xffffffffU);
            /* EmbeddedWizard AlignHorzRight | AlignVertCenter. */
            hud_alignment(owned_lut_hud_shadow,0x14);hud_alignment(owned_lut_hud,0x14);
            hud_wrap(owned_lut_hud_shadow,0);hud_wrap(owned_lut_hud,0);
            if(hud_ellipsis){hud_ellipsis(owned_lut_hud_shadow,1);hud_ellipsis(owned_lut_hud,1);}
            hud_visible(owned_lut_hud_shadow,0);hud_visible(owned_lut_hud,0);
            group_add(owned_page,owned_lut_hud_shadow,0);group_add(owned_page,owned_lut_hud,0);
            owned_lut_hud_handler=new_object(touch_handler_class,NULL);
            if(owned_lut_hud_handler){
                Slot hud_slot=real_new_slot(owned_page,own_lut_hud_release);
                memcpy((char*)owned_lut_hud_handler+0xb0,&hud_slot,sizeof(hud_slot));
                set_enabled(owned_lut_hud_handler,0);
                group_add(owned_page,owned_lut_hud_handler,0);
            }
        }else{owned_lut_hud=owned_lut_hud_shadow=NULL;gui_log("LUT_HUD_DISABLED allocation");}
    }
    if (a5_photo_feature(A5_FEATURE_LUT) && lut_ui_available) {
        void *name=new_object(menu_shadow_text_class,NULL);
        void *strength=new_object(menu_shadow_text_class,NULL);
        void *name_handler=new_object(touch_handler_class,NULL);
        void *strength_handler=new_object(touch_handler_class,NULL);
        if (!name || !strength || !name_handler || !strength_handler) {
            /* LUT is an optional photo-only setting.  Never disarm or alter
             * the already-validated 1x/2x path if this additional UI cannot
             * be constructed. */
            gui_log("LUT_PAGE_DISABLED name=%p strength=%p name_handler=%p strength_handler=%p",name,strength,name_handler,strength_handler);
        } else {
            Slot name_slot=real_new_slot(owned_page,own_lut_name_toggle);
            Slot strength_slot=real_new_slot(owned_page,own_lut_strength_toggle);
            memcpy((char *)name_handler+0xb0,&name_slot,sizeof(name_slot));
            memcpy((char *)strength_handler+0xb0,&strength_slot,sizeof(strength_slot));
            group_add(owned_page,name,0); group_add(owned_page,strength,0);
            group_add(owned_page,name_handler,0); group_add(owned_page,strength_handler,0);
            owned_lut_name=name; owned_lut_strength=strength;
            owned_lut_name_handler=name_handler; owned_lut_strength_handler=strength_handler;
            gui_log("LUT_PAGE name=%p strength=%p name_handler=%p strength_handler=%p",name,strength,name_handler,strength_handler);
        }
    }
    gui_log("GUI_PAGE page=%p icon=%p handler=%p slot=%p/%p",owned_page,owned_icon,handler,slot.a,slot.b);
    gui_trace_action("install_page","owned_objects_installed",&trace_install_action_ns,1);
    in_hook=0;
    if(previous&&previous!=owned_page)unlock_object(previous);
    refresh_ui(1);
}

static void map_scene_notify(void) {
    /* Boot preparation supplies a stable tmpfs inode. Do not recreate or
     * reopen it from GUI callbacks. The normal GUI works without diagnostics. */
    int fd=open(A5_RUN "/ui-scene.notify",O_RDWR|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0)return;
    struct stat info;
    if(fstat(fd,&info)==0&&S_ISREG(info.st_mode)&&info.st_uid==0&&
       (info.st_mode&07777)==0600&&info.st_size==(off_t)sizeof(A5UISceneNotify)) {
        void *mapped=mmap(NULL,sizeof(A5UISceneNotify),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
        if(mapped!=MAP_FAILED)scene_notify=mapped;
    }
    close(fd);
}

static int init_gui(void) {
    if (gui_ready) return 1;
    real_new_slot=(EwNewSlotFn)dlsym(RTLD_NEXT,"EwNewSlot");
    real_signal=(EwSignalFn)dlsym(RTLD_NEXT,"EwSignal");
    if (!real_new_slot || !real_signal) return 0;
    const GuiProfile *profile=exact_gui_binary();
    if (!profile) return 0;
    void *probe=dlsym(RTLD_DEFAULT,"CoreGroup_Add"); Dl_info info;
    if (!probe || !dladdr(probe,&info)) return 0;
    gui_base=info.dli_fbase;
    lock_object=(VoidObjectFn)dlsym(RTLD_DEFAULT,"EwLockObject"); unlock_object=(VoidObjectFn)dlsym(RTLD_DEFAULT,"EwUnlockObject");
    new_object=(NewObjectFn)dlsym(RTLD_DEFAULT,"EwNewObjectIndirect"); new_string=(NewStringFn)dlsym(RTLD_DEFAULT,"EwNewStringAnsi"); new_string_utf8=(NewStringUtf8Fn)dlsym(RTLD_DEFAULT,"EwNewStringUtf8");
    get_auto_object=dlsym(RTLD_DEFAULT,"EwGetAutoObject");
    set_dzoom_support=dlsym(RTLD_DEFAULT,"ArchwayCamera_OnSetIsDzoomSupport");
    update_dzoom_support=dlsym(RTLD_DEFAULT,"ArchwayCamera_updateDzoomSupport");
    get_capture_in_progress=(CaptureInProgressFn)dlsym(RTLD_DEFAULT,"ArchwayCamera_OnGetCaptureInProgress");
    get_device_enable=(ArchwaySystemStateFn)dlsym(RTLD_DEFAULT,"ArchwaySystem_OnGetDeviceEnable");
    is_device_running=(ArchwaySystemStateFn)dlsym(RTLD_DEFAULT,"ArchwaySystem_IsDeviceRunning");
    get_power_level_pre=(ArchwaySystemStateFn)dlsym(RTLD_DEFAULT,"DevicePowerSysMode_OnGetPowerLevelPre");
    get_power_level_processing=(ArchwaySystemStateFn)dlsym(RTLD_DEFAULT,"DevicePowerSysMode_OnGetPowerLevelProcessing");
    get_power_level_done=(ArchwaySystemStateFn)dlsym(RTLD_DEFAULT,"DevicePowerSysMode_OnGetPowerLevelDone");
    stock_user_guide_update=(VoidObjectFn)dlsym(RTLD_DEFAULT,"LiveviewLiveviewPage_updateUserGuide");
    set_zoom_panel_guide=dlsym(RTLD_DEFAULT,"LiveviewLiveviewPage_OnSetFlagShowZoomPanelGuide");
    native_is_photo=dlsym(RTLD_DEFAULT,"ArchwayCamera_IsPhotoMode");
    touch_handler_class=dlsym(RTLD_DEFAULT,"__vmt_CoreSimpleTouchHandler");
    osmo_gui_app_class=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiOsmoApp");
    native_front_app_class=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiBottomLCD");
    native_dialog_class=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiDialogLayer");
    native_usb_frame_class=dlsym(RTLD_DEFAULT,"__vmt_GlobalPopUSBFrame");
    dji_slide_touch_handler_class=dlsym(RTLD_DEFAULT,"__vmt_DjiWebView2SlideTouchHandler");
    menu_shadow_text_class=dlsym(RTLD_DEFAULT,"__vmt_MenuShadowText");
    hud_text_class=dlsym(RTLD_DEFAULT,"__vmt_ViewsText");
    hud_string=(TextFn)dlsym(RTLD_DEFAULT,"ViewsText_OnSetString");
    hud_font=(TextFn)dlsym(RTLD_DEFAULT,"ViewsText_OnSetFont");
    hud_visible=(VisibleFn)dlsym(RTLD_DEFAULT,"ViewsText_OnSetVisible");
    hud_color=dlsym(RTLD_DEFAULT,"ViewsText_OnSetColor");
    hud_alignment=dlsym(RTLD_DEFAULT,"ViewsText_OnSetAlignment");
    hud_wrap=dlsym(RTLD_DEFAULT,"ViewsText_OnSetWrapText");
    hud_ellipsis=dlsym(RTLD_DEFAULT,"ViewsText_OnSetEllipsis");
    hud_bounds=(SetBoundsFn)dlsym(RTLD_DEFAULT,"ViewsText_OnSetBounds");
    aspect_mode_class=dlsym(RTLD_DEFAULT,"__vmt_CameraModeCameraModePage");
    aspect_metadata_descriptor=dlsym(RTLD_DEFAULT,"MetaDatagMetadata");
    aspect_metadata_class=dlsym(RTLD_DEFAULT,"__vmt_MetaDataMetadataClass");
    aspect_stock_mode_status=dlsym(RTLD_DEFAULT,"CameraModeCameraModePage_onModeStatus");
    aspect_update_middle=dlsym(RTLD_DEFAULT,"CameraModeCameraModePage_UpdateMiddleString");
    aspect_bind_model=dlsym(RTLD_DEFAULT,"CameraModeCameraModePage_OnSetCameraSetting1");
    aspect_is_normal_photo=dlsym(RTLD_DEFAULT,"ArchwayCamera_IsNormalPhoto");
    aspect_grid_class=dlsym(RTLD_DEFAULT,"__vmt_LiveviewGridPage");
    grid_image_class=dlsym(RTLD_DEFAULT,"__vmt_DjiWebView2Image");
    grid_image_set_bounds=dlsym(RTLD_DEFAULT,"DjiWebView2Image_OnSetBounds");
    cam_mode_class=dlsym(RTLD_DEFAULT,"__vmt_LiveviewLiveviewCamMode");
    cam_mode_text_setters[0]=dlsym(RTLD_DEFAULT,"LiveviewLiveviewCamMode_OnSetFinalTextNormal");
    cam_mode_text_setters[1]=dlsym(RTLD_DEFAULT,"LiveviewLiveviewCamMode_OnSetFinalTextLevel1");
    cam_mode_text_setters[2]=dlsym(RTLD_DEFAULT,"LiveviewLiveviewCamMode_OnSetFinalTextLevel2");
    stock_photo_caption=dlsym(RTLD_DEFAULT,"LiveviewLiveviewCamMode_ShowPhotoModeText");
    new_string_wide=dlsym(RTLD_DEFAULT,"EwNewString");
    grid_pages_descriptor=dlsym(RTLD_DEFAULT,"ArchwaygPages");
    grid_pages_class=dlsym(RTLD_DEFAULT,"__vmt_ArchwayPages");
    scene_position_class=dlsym(RTLD_DEFAULT,"__vmt_DeviceLiveviewPosition");
    debug_model_class=dlsym(RTLD_DEFAULT,"__vmt_ArchwayDebugModel");
    advanced_descriptor=dlsym(RTLD_DEFAULT,"DeviceTestgAdvanced");
    advanced_class=dlsym(RTLD_DEFAULT,"__vmt_DeviceTestAdvanced");
    stock_debug_observer=dlsym(RTLD_DEFAULT,"ArchwayDebugModel_onDebugMode");
    debug_get_flag=dlsym(RTLD_DEFAULT,"ArchwayDebugModel_OnGetDebugFlag");
    stock_factory_text=dlsym(RTLD_DEFAULT,"LiveviewLiveviewPage_onShowFactoryText");
    stock_debug_page=dlsym(RTLD_DEFAULT,"CameraCtrlCameraCtrlPage_ShowDebugPage");
    factory_text_set_visible=dlsym(RTLD_DEFAULT,"CoreGroup__OnSetVisible");
    show_engineering_ui=read_engineering_ui();
    lut_auto_text_class=dlsym(RTLD_DEFAULT,"__vmt_MenuDjiAutoSizeText");
    lut_font_refresh_body=dlsym(RTLD_DEFAULT,"MenuDjiAutoSizeText_RefreshFont");
    core_group_class=dlsym(RTLD_DEFAULT,"__vmt_CoreGroup");
    archway_system_class=dlsym(RTLD_DEFAULT,"__vmt_ArchwaySystem");
    power_sys_mode_class=dlsym(RTLD_DEFAULT,"__vmt_DevicePowerSysMode");
    group_visible=(VisibleFn)dlsym(RTLD_DEFAULT,"CoreGroup_OnSetVisible"); group_get_visible=dlsym(RTLD_DEFAULT,"CoreGroup_OnGetVisible"); group_get_embedded=dlsym(RTLD_DEFAULT,"CoreGroup_OnGetEmbedded"); frame_visible=(VisibleFn)dlsym(RTLD_DEFAULT,"ViewsFrame_OnSetVisible");
    set_string=(TextFn)dlsym(RTLD_DEFAULT,"MenuShadowText_OnSetString"); get_bounds=(BoundsFn)dlsym(RTLD_DEFAULT,"CoreRectView_OnGetBounds");
    set_bounds=(SetBoundsFn)dlsym(RTLD_DEFAULT,"CoreRectView_OnSetBounds");
    invalidate_area=(SetBoundsFn)dlsym(RTLD_DEFAULT,"CoreGroup__InvalidateArea");
    point1=(PointFn)dlsym(RTLD_DEFAULT,"CoreQuadView_OnSetPoint1"); point2=(PointFn)dlsym(RTLD_DEFAULT,"CoreQuadView_OnSetPoint2");
    point3=(PointFn)dlsym(RTLD_DEFAULT,"CoreQuadView_OnSetPoint3"); point4=(PointFn)dlsym(RTLD_DEFAULT,"CoreQuadView_OnSetPoint4");
    set_enabled=(EnabledFn)dlsym(RTLD_DEFAULT,"CoreSimpleTouchHandler_OnSetEnabled"); group_add=(GroupAddFn)probe;
    group_remove=dlsym(RTLD_DEFAULT,"CoreGroup_Remove");
    quad_rect=dlsym(RTLD_DEFAULT,"CoreQuadView_HasRectShape");
    quad_inside=dlsym(RTLD_DEFAULT,"CoreQuadView_IsPointInside");
    get_root=dlsym(RTLD_DEFAULT,"CoreView_GetRoot");
    drive_hit=dlsym(RTLD_DEFAULT,"CoreRoot_DriveCursorHitting");
    drive_move=dlsym(RTLD_DEFAULT,"CoreRoot_DriveCursorMovement");
    lock_layer_class=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiLockScreenLayer");
    lock_state=dlsym(RTLD_DEFAULT,"OsmoGuiLockScreenLayer_OnGetScreenLockState");
    unlock_screen=dlsym(RTLD_DEFAULT,"OsmoGuiLockScreenLayer_UnlockScreen");
    enum_option_class=dlsym(RTLD_DEFAULT,"__vmt_DjiDataEnumOption");
    enum_option_parent_class=dlsym(RTLD_DEFAULT,"__vmt_DjiDataIntItemOption");
    int_option_list100_class=dlsym(RTLD_DEFAULT,"__vmt_DjiDataIntOptionList100");
    str_option_list100_class=dlsym(RTLD_DEFAULT,"__vmt_DjiDataStringOptionList100");
    universal_list_page_class=dlsym(RTLD_DEFAULT,"__vmt_ImageSettingUniversalListPage");
    menu_set_int_vessel=dlsym(RTLD_DEFAULT,"DjiDataIntItemOption_OnSetIntVessel");
    menu_set_str_vessel=dlsym(RTLD_DEFAULT,"DjiDataIntItemOption_OnSetStrVessel");
    menu_set_int_len=dlsym(RTLD_DEFAULT,"DjiDataIntOptionListBase_OnSetLen");
    menu_set_str_len=dlsym(RTLD_DEFAULT,"DjiDataStringOptionListBase_OnSetLen");
    menu_set_int=dlsym(RTLD_DEFAULT,"DjiDataIntOptionList100_SetOptionInt");
    menu_set_string=dlsym(RTLD_DEFAULT,"DjiDataStringOptionList100_SetOptionString");
    menu_bind_left=dlsym(RTLD_DEFAULT,"ImageSettingUniversalListPage_OnSetLeftListOption");
    menu_bind_right=dlsym(RTLD_DEFAULT,"ImageSettingUniversalListPage_OnSetRightListOption");
    menu_bind_switch=dlsym(RTLD_DEFAULT,"ImageSettingUniversalListPage_OnSetSwitchEnumOption");
    group_enabled=dlsym(RTLD_DEFAULT,"CoreGroup_OnSetEnabled");
    switch_left_caption=dlsym(RTLD_DEFAULT,"ImageSettingSimpleSwitchButton_OnSetLeftCaption");
    switch_right_caption=dlsym(RTLD_DEFAULT,"ImageSettingSimpleSwitchButton_OnSetRightCaption");
    switch_mode=dlsym(RTLD_DEFAULT,"ImageSettingSimpleSwitchButton_OnSetIsAutoMode");
    switch_slot=dlsym(RTLD_DEFAULT,"ImageSettingSimpleSwitchButton_OnSetOnModeSwitch");
    dynamic_text_btn_class=dlsym(RTLD_DEFAULT,"__vmt_ImageSettingDynamicTextBtn");
    menu_layer_class=dlsym(RTLD_DEFAULT,"__vmt_OsmoGuiMenuLayer");
    image_setting_panel_class=dlsym(RTLD_DEFAULT,"__vmt_ImageSettingImageSettingPannel");
    show_menu=dlsym(RTLD_DEFAULT,"OsmoGuiMenuLayer_ShowMenu");
    dynamic_release=dlsym(RTLD_DEFAULT,"ImageSettingDynamicTextBtn_OnRelease");
    if (!lock_object||!unlock_object||!new_object||!new_string||!new_string_utf8||!touch_handler_class||!group_visible||!group_get_visible||!frame_visible||!set_string||!get_bounds||!point1||!point2||!point3||!point4||!set_enabled||!get_auto_object||!set_dzoom_support||!update_dzoom_support||!group_remove) return 0;
    /* The former corner labels are retired.  The fourth Panel entry and its
     * original dynamic-button backing are already accepted; the LUT page owns
     * only its native vessels and never changes the Panel's item vector. */
    lut_ui_available=0;
    stock_show_buttons=dlsym(RTLD_DEFAULT,"ImageSettingImageSettingPannel_showButtons");
    panel_hide=dlsym(RTLD_DEFAULT,"ImageSettingImageSettingPannel_HideThisPage");
    panel_show=dlsym(RTLD_DEFAULT,"ImageSettingImageSettingPannel_ShowThisPage");
    advanced_format=dlsym(RTLD_DEFAULT,"MenuAdvancedText_OnSetFormatString");
    menu_native_ready=enum_option_class&&enum_option_parent_class&&int_option_list100_class&&str_option_list100_class&&universal_list_page_class&&menu_set_int_vessel&&menu_set_str_vessel&&menu_set_int_len&&menu_set_str_len&&menu_set_int&&menu_set_string&&menu_bind_left&&menu_bind_right&&menu_bind_switch&&group_enabled&&switch_left_caption&&switch_right_caption&&switch_mode&&switch_slot&&dynamic_text_btn_class&&image_setting_panel_class&&stock_show_buttons&&panel_hide&&panel_show&&advanced_format&&set_bounds;
    A5LutMenuFontApi font_api={
        .new_object=(A5LutFontNewObjectFn)new_object,.lock_object=(A5LutFontLockFn)lock_object,
        .resources_font_init=(A5LutFontResourcesInitFn)dlsym(RTLD_DEFAULT,"ResourcesFont_Init"),
        .glyph_available=(A5LutFontGlyphFn)dlsym(RTLD_DEFAULT,"EwIsGlyphAvailable"),
        .get_visible=(A5LutFontGetVisibleFn)group_get_visible,
        .resources_font_class=dlsym(RTLD_DEFAULT,"__vmt_ResourcesFont"),
        .menu_shadow_text_class=menu_shadow_text_class,.core_group_class=core_group_class,
        .font48_zh_descriptor=dlsym(RTLD_DEFAULT,"FontsSize48ZH"),.main_base=gui_base,.trace=gui_font_trace,
        .font38_zh_descriptor=dlsym(RTLD_DEFAULT,"FontsSize38ZH"),
        .font20_zh_descriptor=dlsym(RTLD_DEFAULT,"FontsSize20ZH"),
        .font32_zh_descriptor=dlsym(RTLD_DEFAULT,"FontsSize32ZH")};
    (void)a5_lut_menu_font_init(&font_api);
    map_scene_notify();
    active_profile=profile;gui_ready=1; gui_log("GUI_READY base=%p show=%p update=%p lut_ui=%d",gui_base,(char *)gui_base+profile->show_rva,(char *)gui_base+profile->update_rva,lut_ui_available); return 1;
}

Slot EwNewSlot(void *object, void (*callback)(void *)) {
    if (!real_new_slot) real_new_slot=(EwNewSlotFn)dlsym(RTLD_NEXT,"EwNewSlot");
    if (!real_new_slot) return (Slot){0,0};
    if(!gui_ready&&!init_attempted){init_attempted=1;init_gui();}
    if(!gui_ready)return real_new_slot(object,callback);
    if(object&&factory_text_set_visible&&stock_factory_text&&callback==stock_factory_text)
        return real_new_slot(object,engineering_factory_text);
    if(object&&stock_debug_page&&callback==stock_debug_page)
        return real_new_slot(object,engineering_debug_page);
    if(object&&aspect_grid_class&&*(void**)((char*)object+0x18)==aspect_grid_class&&aspect_grid!=object) {
        memset(grid_images,0,sizeof(grid_images));
        aspect_grid=object;
    }
    if(object&&debug_model_class&&*(void**)((char*)object+0x18)==debug_model_class)
        debug_model=object;
    /* Capture only a pre-existing exact-class object that the OEM itself is
     * wiring.  No EwGetAutoObject or offset inference is used for power
     * diagnostics; the reference is locked like the existing camera object. */
    if(object&&archway_system_class&&*(void**)((char*)object+0x18)==archway_system_class&&!archway_system_object){
        lock_object(object);archway_system_object=object;
        (void)gui_trace_status_changed("archway_system_captured");
    }
    if(object&&power_sys_mode_class&&*(void**)((char*)object+0x18)==power_sys_mode_class&&!power_sys_mode_object){
        lock_object(object);power_sys_mode_object=object;
        (void)gui_trace_status_changed("power_sys_mode_captured");
    }
    if(stock_user_guide_update&&(void*)callback==(void*)stock_user_guide_update)
        return real_new_slot(object,own_user_guide_update);
    if(creating_lut_entry && dynamic_release && (void*)callback==dynamic_release) {
        gui_log("LUT_MENU_RELEASE_SLOT entry=%p",object);
        return real_new_slot(object,own_lut_menu_release);
    }
    if(a5_photo_feature(A5_FEATURE_CROP)&&object&&aspect_mode_class&&*(void**)((char*)object+0x18)==aspect_mode_class) {
        if(callback==aspect_stock_mode_status)return real_new_slot(object,aspect_mode_status);
        if(callback==aspect_update_middle)return real_new_slot(object,aspect_middle_changed);
    }
    if (in_hook) return real_new_slot(object,callback);
    if(object && image_setting_panel_class && *(void**)((char*)object+0x18)==image_setting_panel_class && captured_panel!=object &&
       !catalog_scan_pending && !lut_page_is_current() && panel_effectively_visible(object)) {
        lock_object(object);void *old=captured_panel;captured_panel=object;
        gui_log("LUT_MENU_PANEL_CAPTURE panel=%p",object);
        /* Keep the prior panel until install has detached its owned entry. */
        if(old && old!=lut_entry_panel)unlock_object(old);
    }
    const GuiProfile *profile=active_profile;
    if (!profile) return real_new_slot(object,callback);
    void *show=(char *)gui_base+profile->show_rva, *update=(char *)gui_base+profile->update_rva;
    if ((void *)callback==show) {
        Slot result=real_new_slot(object,callback); ui_thread=pthread_self(); ui_thread_known=1;
        if(candidate_page!=object){
            if(candidate_page&&candidate_page!=owned_page)unlock_object(candidate_page);
            candidate_page=object;if(object!=owned_page)lock_object(object);
        }
        gui_log("GUI_SHOW_SLOT page=%p slot=%p/%p",object,result.a,result.b);
        if(gui_power_allows("show_slot_install"))install_page();
        return result;
    }
    if (a5_photo_feature(A5_FEATURE_ZOOM)&&(void *)callback==update) {
        stock_icon_update=callback; candidate_icon=object; ui_thread=pthread_self(); ui_thread_known=1;
        gui_log("GUI_ICON_SLOT icon=%p",object); return real_new_slot(object,icon_update_wrapper);
    }
    return real_new_slot(object,callback);
}

void EwSignal(Slot slot, void *sender) {
    if (!real_signal) real_signal=(EwSignalFn)dlsym(RTLD_NEXT,"EwSignal");
    if (!real_signal) return;
    ++signal_depth;real_signal(slot,sender);--signal_depth; /* never consume stock UI signals */
    if(gui_ready&&on_ui_thread())(void)gui_trace_status_changed("post_native");
    int power_allowed=gui_ready&&on_ui_thread()&&gui_power_allows("post_native_work");
    int force_power_refresh=power_allowed&&gui_power_recovered();
    /* Menu visibility is an immediate boundary, not a 250ms cosmetic refresh.
     * Handle it even inside native ShowMenu's nested signal sequence. */
    if(power_allowed)hide_lut_hud_if_blocked();
    if (power_allowed && !in_hook) refresh_ui((gui_photo_mode()&&lut_hud_menu_transition())||force_power_refresh);
    if(power_allowed&&!in_hook&&signal_depth==0) {
        install_page();
        uint64_t now=now_ns();
        if(now>=aspect_next_refresh) {
            aspect_next_refresh=now+40000000ULL;
            process_ui_scene(now,1);
            in_hook=1;
            refresh_engineering_ui(now);
            if(a5_photo_feature(A5_FEATURE_CROP)&&gui_photo_mode()){
                aspect_ui_active=1;
                refresh_aspect_choices();
                A5PhotoCrop aspect=a5_photo_aspect();
                sync_aspect_grid(aspect);
                sync_aspect_mode_label(aspect);
            }else if(aspect_ui_active&&owned_page&&get_root(owned_page)){
                aspect_pending=A5_PHOTO_FULL;
                sync_aspect_grid(A5_PHOTO_FULL);
                sync_aspect_mode_label(A5_PHOTO_FULL);
                aspect_ui_active=0;
            }
            sync_factory_debug(now);
            in_hook=0;
        }
        if(!lut_page_is_current())install_lut_menu_entry();
        poll_catalog_scan();
        a5_lut_menu_font_set_active(lut_font_scope());
        redraw_lut_if_due();
    }
    /* Never inject diagnostic actions between native ShowMenu's counter
     * signal and its subsequent child-page install. */
    if(gui_ready&&!in_hook&&on_ui_thread()&&signal_depth==0) {
        if(!power_allowed)process_ui_scene(0,0);
        sync_startup_layout(power_allowed);
        if(power_allowed)process_ui_test();
        else process_ui_observe();
    }
}

static void process_ui_scene(uint64_t now, int power_allowed) {
    if(!scene_notify||!active_profile)return;
    unsigned display=active_profile==&gui_profiles[0]?0U:1U;
    uint32_t *pending=&scene_notify->pending[display];
    /* Only an explicit C5 request reaches the filesystem. Each GUI claims
     * its own notification on the existing owning-thread callback. */
    if(!__atomic_load_n(pending,__ATOMIC_RELAXED)||
       !__atomic_exchange_n(pending,0,__ATOMIC_ACQUIRE))return;
    uint64_t deadline=__atomic_load_n(&scene_notify->deadline_ns,__ATOMIC_RELAXED);
    if(!now)now=now_ns();
    if(now>=deadline)return;
    A5UISceneRequest request;
    if(!a5_ui_scene_request(&request,deadline))return;

    A5UIScene scene={.power_allowed=power_allowed};
    if(power_allowed) {
        scene.app=startup_layout_native_app();
        scene.menu_layer=scene.app?*(void**)((char*)scene.app+0x4b8):NULL;
        scene.liveview=owned_page;
        scene.lut_page=lut_page_is_current()?lut_menu_page:NULL;
        scene.pages=scene_pages?scene_pages:grid_pages;
        scene.position=scene_position;
        scene.pages_class=grid_pages_class;
        scene.position_class=scene_position_class;
        scene.grid_class=aspect_grid_class;
        scene.grid_image_class=grid_image_class;
        scene.shadow_text_class=menu_shadow_text_class;
        scene.auto_text_class=lut_auto_text_class;
        scene.last_layout_refresh_ns=scene_last_layout_refresh_ns;
        scene.usb_dialog=scene.app&&native_dialog_class&&native_usb_frame_class?
                         startup_layout_usb_open(scene.app):-1;
        scene.photo_aspect=-1;
        scene.photo_zoom=-1;
        if(gui_photo_mode()){
            scene.photo_aspect=(int)a5_photo_aspect();
            scene.photo_zoom=gui_photo_zoom()?a5_zoom():1;
        }
    }
    a5_ui_scene_publish(&request,display,&scene);
}

__attribute__((visibility("hidden")))
void *a5_gui_load_resource_scoped(void *descriptor,void *resource_class,void *caller,void *self_hint) {
    if(!real_load_resource)real_load_resource=(LoadResourceFn)dlsym(RTLD_NEXT,"EwLoadResource");
    if(gui_ready&&on_ui_thread()) {
        int owned_request=a5_lut_font_request_owned((uintptr_t)caller,(uintptr_t)lut_font_refresh_body,
              lut_auto_text_class,a5_photo_lut_menu_page(),self_hint);
        a5_lut_menu_font_set_active(lut_font_scope()||owned_request);
        a5_lut_menu_font_trace_request(descriptor,resource_class,caller);
        void *custom=a5_lut_menu_font_resolve(descriptor,resource_class);
        if(custom){
            if(owned_request&&font_owner_scope_hits++<32)
                gui_log("LUT_FONT_OWNER self=%p caller=%p descriptor=%p custom=%p visible=%d build=%u",self_hint,caller,descriptor,custom,lut_page_is_current(),lut_font_build_depth);
            if(lut_font_build_depth&&font_resource_returns++<64)
                gui_log("LUT_FONT_RETURN descriptor=%p custom=%p build=%u",descriptor,custom,lut_font_build_depth);
            return custom;
        }
    }
    return real_load_resource?real_load_resource(descriptor,resource_class):NULL;
}

/* An explicitly requested diagnostic uses the real EW root hit-test on its
 * owning thread. This separates widget wiring from Linux/BSP input routing. */
static int diagnostic_refresh_lut_fonts(void) {
    void *page=a5_photo_lut_menu_page();if(!page||!lut_font_refresh_body||!lut_auto_text_class)return -1;
    void *queue[256]={page,(char*)page+0x6f8,(char*)page+0xe38},*texts[256];
    unsigned count=3,used=0;
    for(unsigned at=0;at<count&&at<256;at++){
        void *node=queue[at];int seen=0;for(unsigned i=0;i<at;i++)if(queue[i]==node){seen=1;break;}
        if(!node||seen)continue;
        if(*(void**)((char*)node+0x18)==lut_auto_text_class){if(used<256)texts[used++]=node;continue;}
        void *vmt=*(void**)node;int group=0;
        for(unsigned i=0;i<12&&vmt;i++){
            if(*(uint32_t*)vmt!=0x434c4153U)break;
            if(vmt==core_group_class){group=1;break;}vmt=*(void**)((char*)vmt+0x10);
        }
        if(!group)continue;
        void *child=*(void**)((char*)node+0x68);
        for(unsigned i=0;i<200&&child&&count<256;i++){
            if(*(void**)((char*)child+0x30)!=node)break;
            queue[count++]=child;child=*(void**)((char*)child+0x28);
        }
    }
    char path[160],part[170];snprintf(path,sizeof(path),A5_RUN "/font-proof-%ld.json",(long)getpid());
    snprintf(part,sizeof(part),"%s.part",path);FILE *f=fopen(part,"w");if(!f)return -1;
    unsigned tested=0,wrong=0;unsigned long prior=font_owner_scope_hits;
    fprintf(f,"{\"pid\":%ld,\"visible\":%s,\"rows\":[",(long)getpid(),lut_page_is_current()?"true":"false");
    for(unsigned i=0;i<used;i++){
        void *text=texts[i];unsigned size=*(uint32_t*)((char*)text+0x320);
        if(size!=38&&size!=48)continue;void *expected=a5_lut_menu_font_get(size);if(!expected)continue;
        void *before=*(void**)((char*)text+0x68);
        ((VoidObjectFn)lut_font_refresh_body)(text);
        void *after=*(void**)((char*)text+0x68);int ok=after==expected;
        fprintf(f,"%s{\"text\":\"%p\",\"size\":%u,\"before\":\"%p\",\"after\":\"%p\",\"expected\":\"%p\",\"ok\":%s}",tested?",":"",text,size,before,after,expected,ok?"true":"false");tested++;wrong+=!ok;
    }
    fprintf(f,"],\"tested\":%u,\"wrong\":%u,\"owner_hits\":%lu}\n",tested,wrong,font_owner_scope_hits-prior);
    int failed=ferror(f);if(fclose(f))failed=1;if(failed||rename(part,path))return -1;
    gui_log("LUT_FONT_PROOF visible=%d tested=%u wrong=%u owner_hits=%lu",lut_page_is_current(),tested,wrong,font_owner_scope_hits-prior);
    return tested&&!wrong?0:-1;
}
/* Shutdown diagnostics may write an evidence snapshot, but never drive a
 * page, a hit test, or a visibility/capability mutation. */
static void process_ui_observe(void) {
    char observe_path[160];snprintf(observe_path,sizeof(observe_path),A5_RUN "/ui-observe-%ld",(long)getpid());
    if(access(observe_path,F_OK)!=0)return;
    char label[40]={0};int fd=open(observe_path,O_RDONLY|O_NOFOLLOW);unlink(observe_path);
    ssize_t n=fd>=0?read(fd,label,sizeof(label)-1):0;if(fd>=0)close(fd);
    if(n<=0)snprintf(label,sizeof(label),"latest");
    for(unsigned i=0;label[i];i++)if(!((label[i]>='a'&&label[i]<='z')||(label[i]>='A'&&label[i]<='Z')||(label[i]>='0'&&label[i]<='9')||label[i]=='-'||label[i]=='_')){label[i]=0;break;}
    void *p=a5_photo_lut_menu_page(),*r=NULL;
    if(p&&*(void**)((char*)p+0x30))r=get_root(p);if(!r&&captured_panel)r=get_root(captured_panel);if(!r)r=get_root(owned_page);
    void *menu_layer=current_menu_layer();if(!r&&menu_layer)r=*(void**)((char*)menu_layer+0x188);
    char prefix[224],state_path[240];snprintf(prefix,sizeof(prefix),A5_RUN "/ui-%ld-%s",(long)getpid(),label);snprintf(state_path,sizeof(state_path),"%s.state.json",prefix);
    A5UIProbe state={owned_page,camera_object,captured_panel,lut_entry,p,r,camera_object&&get_capture_in_progress?(int)get_capture_in_progress(camera_object):-1,menu_layer,lut_return_parent,menu_parent_is_active(lut_return_parent,menu_layer),lut_return_menu_count};
    int previous=in_hook;in_hook=1;int status=a5_ui_probe(&state,state_path);
    int pixels=access(A5_RUN "/ui-render-offscreen-enabled",F_OK)==0&&active_profile==&gui_profiles[0]&&r?a5_ew_ui_capture(r,prefix):-99;
    in_hook=previous;
    gui_log("UI_OBSERVE_READONLY label=%s state_rc=%d pixels_rc=%d render=%s prefix=%s",label,status,pixels,pixels==-99?"skipped":"enabled",prefix);
}
static void process_ui_test(void) {
    static int phase,dispatching,drag_active,drag_x0,drag_y0,drag_x1,drag_y1,drag_steps,drag_sent;
    static uint64_t release_at,point,drag_started,drag_duration;static void *root;
    if(access(A5_RUN "/diagnostics-enabled",F_OK)!=0)return;
    if(dispatching||!owned_page||!get_root||!drive_hit)return;
    /* Diagnostics-only drag: strict 712x400 coordinates, bounded duration
     * and native CoreRoot down/move/up calls. Progress happens on ordinary
     * GUI signals; no sleep or synthetic event thread is introduced. */
    if(drag_active) {
        uint64_t now=now_ns(),elapsed=now-drag_started;
        unsigned wanted=(unsigned)((elapsed*drag_steps)/drag_duration);
        if(wanted>=(unsigned)drag_steps)wanted=(unsigned)drag_steps;
        while((unsigned)drag_sent<wanted) {
            unsigned n=(unsigned)++drag_sent;
            int x=drag_x0+(int)(((long long)(drag_x1-drag_x0)*n)/drag_steps);
            int y=drag_y0+(int)(((long long)(drag_y1-drag_y0)*n)/drag_steps);
            uint64_t raw=0;if(!logical_driver_point(root,x,y,&raw)){gui_log("GUI_DRAG_ABORT projection");drag_active=0;return;}
            dispatching=1;int rc=drive_move(root,raw);dispatching=0;
            gui_log("GUI_DRAG_MOVE step=%u/%d logical=%d,%d raw=%d,%d rc=%d",n,drag_steps,x,y,(int)(uint32_t)raw,(int)(uint32_t)(raw>>32),rc);
        }
        if((unsigned)drag_sent>=(unsigned)drag_steps) {
            uint64_t raw=0;if(!logical_driver_point(root,drag_x1,drag_y1,&raw)){gui_log("GUI_DRAG_ABORT projection_up");drag_active=0;return;}
            dispatching=1;int rc=drive_hit(root,0,0,raw);dispatching=0;
            gui_log("GUI_DRAG_UP logical=%d,%d raw=%d,%d rc=%d",drag_x1,drag_y1,(int)(uint32_t)raw,(int)(uint32_t)(raw>>32),rc);drag_active=0;
        }
        return;
    }
    char drag_path[160];snprintf(drag_path,sizeof(drag_path),A5_RUN "/ui-drag-%ld",(long)getpid());
    if(access(drag_path,F_OK)==0) {
        char text[80]={0},extra=0;int fd=open(drag_path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);unlink(drag_path);
        ssize_t n=fd>=0?read(fd,text,sizeof(text)-1):-1;if(fd>=0)close(fd);
        int x0,y0,x1,y1,ms;
        void *drag_root=captured_panel?get_root(captured_panel):get_root(owned_page);
        if(n>0&&sscanf(text,"%d %d %d %d %d %c",&x0,&y0,&x1,&y1,&ms,&extra)==5&&
           !phase&&x0>=0&&x0<712&&x1>=0&&x1<712&&y0>=0&&y0<400&&y1>=0&&y1<400&&ms>=200&&ms<=1000&&drag_root&&drive_move) {
            uint64_t raw=0;if(!logical_driver_point(drag_root,x0,y0,&raw)){gui_log("GUI_DRAG_REJECT projection");return;}
            root=drag_root;drag_x0=x0;drag_y0=y0;drag_x1=x1;drag_y1=y1;drag_duration=(uint64_t)ms*1000000ULL;drag_steps=ms<600?8:12;drag_sent=0;drag_started=now_ns();
            dispatching=1;int rc=drive_hit(root,1,0,raw);dispatching=0;drag_active=1;
            gui_log("GUI_DRAG_DOWN logical=%d,%d raw=%d,%d end=%d,%d duration=%d steps=%d rc=%d",x0,y0,(int)(uint32_t)raw,(int)(uint32_t)(raw>>32),x1,y1,ms,drag_steps,rc);
        } else gui_log("GUI_DRAG_REJECT bytes=%ld root=%p move=%p",(long)n,drag_root,(void*)drive_move);
        return;
    }
    char action_path[160];snprintf(action_path,sizeof(action_path),A5_RUN "/ui-action-%ld",(long)getpid());
    if(access(action_path,F_OK)==0) {
        char command[48]={0};int value=0,fd=open(action_path,O_RDONLY|O_NOFOLLOW);unlink(action_path);
        ssize_t n=fd>=0?read(fd,command,sizeof(command)-1):-1;if(fd>=0)close(fd);
        char action[24]={0};int rc=-1;
        if(n>0&&sscanf(command,"%23s %d",action,&value)>=1) {
            void *p=a5_photo_lut_menu_page();dispatching=1;
            if(!strcmp(action,"zoom-guide")&&(value==0||value==1)&&owned_page&&set_zoom_panel_guide&&gui_power_allows("diag_zoom_guide")) {
                set_zoom_panel_guide(owned_page,(uint8_t)value);rc=0;
            } else if(!strcmp(action,"zoom-toggle")&&owned_handler&&gui_photo_zoom()&&gui_power_allows("diag_zoom_toggle")) {
                own_toggle(owned_page);rc=0;
            } else if(p&&!strcmp(action,"enable")&&(value==0||value==1)&&!lut_busy_or_unavailable("DIAG_ENABLE")) {
                switch_mode((char*)p+0x24c0,(uint8_t)value);rc=0;
            } else if(p&&!strcmp(action,"font-proof")&&!lut_busy_or_unavailable("FONT_PROOF")) {
                /* One explicit native-refresh test, never a frame/signal loop. */
                rc=diagnostic_refresh_lut_fonts();
            } else if(p&&(!strcmp(action,"left")||!strcmp(action,"right"))&&!lut_busy_or_unavailable("DIAG_OPTION")) {
                unsigned offset=!strcmp(action,"left")?0x6d0:0x6d8;void *m=*(void**)((char*)p+offset);
                if(m&&value>=0) {void **v=*(void***)m;unsigned(*count)(void*)=(void*)v[0x68/8];void(*set)(void*,unsigned)=(void*)v[0x78/8];if(count&&set&&(unsigned)value<count(m)){set(m,(unsigned)value);rc=0;}}
            } else if(!strcmp(action,"back")||!strcmp(action,"settings-close")) {
                if(diagnostics_back_current())rc=0;
            } else if(!strcmp(action,"native-entry")&&captured_panel&&dynamic_release&&
                      panel_effectively_visible(captured_panel)&&value>=0&&value<PANEL_ITEM_CAPACITY) {
                uint32_t count=*(uint32_t*)((char*)captured_panel+0x2468);
                void *item=((void**)((char*)captured_panel+0x1f0))[value];
                if((uint32_t)value<count&&item&&item!=lut_entry&&
                   *(void**)((char*)item+0x30)==captured_panel&&
                   *(void**)((char*)item+0x18)==dynamic_text_btn_class) {
                    ((void(*)(void*))dynamic_release)(item);rc=0;
                }
            } else if(!strcmp(action,"open")&&lut_entry) {own_lut_menu_release(lut_entry);rc=0;}
            else if(!strcmp(action,"layout")) {
                if(refresh_native_layout("diagnostic"))rc=0;
            }
            dispatching=0;
        }
        gui_log("UI_ACTION_REQUEST action=%s value=%d accepted=%d",action,value,rc);
        return;
    }
    char observe_path[160];snprintf(observe_path,sizeof(observe_path),A5_RUN "/ui-observe-%ld",(long)getpid());
    if(access(observe_path,F_OK)==0) {
        char label[40]={0};int fd=open(observe_path,O_RDONLY|O_NOFOLLOW);unlink(observe_path);
        ssize_t n=fd>=0?read(fd,label,sizeof(label)-1):0;if(fd>=0)close(fd);
        if(n<=0)snprintf(label,sizeof(label),"latest");
        for(unsigned i=0;label[i];i++)if(!((label[i]>='a'&&label[i]<='z')||(label[i]>='A'&&label[i]<='Z')||(label[i]>='0'&&label[i]<='9')||label[i]=='-'||label[i]=='_')){label[i]=0;break;}
        void *p=a5_photo_lut_menu_page(),*r=NULL;
        if(p&&*(void**)((char*)p+0x30))r=get_root(p);
        if(!r&&captured_panel)r=get_root(captured_panel);
        if(!r)r=get_root(owned_page);
        void *menu_layer=current_menu_layer();
        if(!r&&menu_layer)r=*(void**)((char*)menu_layer+0x188);
        char prefix[224],state_path[240];snprintf(prefix,sizeof(prefix),A5_RUN "/ui-%ld-%s",(long)getpid(),label);snprintf(state_path,sizeof(state_path),"%s.state.json",prefix);
        A5UIProbe state={owned_page,camera_object,captured_panel,lut_entry,p,r,camera_object&&get_capture_in_progress?(int)get_capture_in_progress(camera_object):-1,menu_layer,lut_return_parent,menu_parent_is_active(lut_return_parent,menu_layer),lut_return_menu_count};
        dispatching=1;int previous=in_hook;in_hook=1;
        int status=a5_ui_probe(&state,state_path);
        int pixels=access(A5_RUN "/ui-render-offscreen-enabled",F_OK)==0&&active_profile==&gui_profiles[0]&&r?a5_ew_ui_capture(r,prefix):-99;
        in_hook=previous;dispatching=0;
        gui_log("UI_OBSERVE label=%s state_rc=%d pixels_rc=%d render=%s prefix=%s",label,status,pixels,pixels==-99?"skipped":"enabled",prefix);
        return;
    }
    char settings_path[160];snprintf(settings_path,sizeof(settings_path),A5_RUN "/ui-open-settings-%ld",(long)getpid());
    if(access(settings_path,F_OK)==0) {
        unlink(settings_path);
        if(!diagnostics_settings_can_open()) {
            gui_log("GUI_NATIVE_SETTINGS_REJECT current_menu_or_counter");return;
        }
        void *descriptor=dlsym(RTLD_DEFAULT,"ArchwaygPages"),*klass=dlsym(RTLD_DEFAULT,"__vmt_ArchwayPages");
        void (*open_flag)(void*,uint32_t)=dlsym(RTLD_DEFAULT,"ArchwayPages_OnSetFlagShowImageSettingPage");
        if(descriptor&&klass&&open_flag&&get_auto_object) {
            dispatching=1;void *pages=get_auto_object(descriptor,klass);
            if(pages)open_flag(pages,1);dispatching=0;
            gui_log("GUI_NATIVE_SETTINGS_OPEN pages=%p",pages);
        }
        return;
    }
    char lut_path[160];snprintf(lut_path,sizeof(lut_path),A5_RUN "/ui-open-lut-%ld",(long)getpid());
    if(access(lut_path,F_OK)==0) {
        unlink(lut_path);dispatching=1;
        if(lut_entry)own_lut_menu_release(lut_entry);
        dispatching=0;return;
    }
    char unlock_path[160];snprintf(unlock_path,sizeof(unlock_path),A5_RUN "/ui-unlock-%ld",(long)getpid());
    if(access(unlock_path,F_OK)==0){
        unlink(unlock_path);
        if(lock_layer_class&&lock_state&&unlock_screen){
            void *group=owned_page;
            for(int depth=0;group&&depth<8;depth++){
                void *child=*(void**)((char*)group+0x68);
                for(int count=0;child&&count<180;count++){
                    if(*(void**)((char*)child+0x30)!=group)break;
                    if(*(void**)child==lock_layer_class){
                        uint32_t before=lock_state(child);dispatching=1;unlock_screen(child);dispatching=0;
                        gui_log("GUI_UNLOCK_NATIVE before=%u after=%u",before,lock_state(child));return;
                    }
                    child=*(void**)((char*)child+0x28);
                }
                group=*(void**)((char*)group+0x30);
            }
        }
        gui_log("GUI_UNLOCK_NATIVE no_matching_layer");return;
    }
    char logical_hit_path[160];snprintf(logical_hit_path,sizeof(logical_hit_path),A5_RUN "/ui-hit-logical-%ld",(long)getpid());
    if(access(logical_hit_path,F_OK)==0) {
        char text[48]={0},extra=0;int fd=open(logical_hit_path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);unlink(logical_hit_path);
        ssize_t n=fd>=0?read(fd,text,sizeof(text)-1):-1;if(fd>=0)close(fd);int x,y;
        void *hit_root=captured_panel?get_root(captured_panel):get_root(owned_page);uint64_t raw=0;
        if(!hit_root)hit_root=aspect_app;
        if(!phase&&!drag_active&&n>0&&sscanf(text,"%d %d %c",&x,&y,&extra)==2&&logical_driver_point(hit_root,x,y,&raw)) {
            root=hit_root;point=raw;phase=1;dispatching=1;int rc=drive_hit(root,1,0,raw);dispatching=0;release_at=now_ns()+120000000ULL;
            gui_log("GUI_HIT_LOGICAL down=%d logical=%d,%d raw=%d,%d",rc,x,y,(int)(uint32_t)raw,(int)(uint32_t)(raw>>32));
        } else gui_log("GUI_HIT_LOGICAL_REJECT bytes=%ld",(long)n);
        return;
    }
    if(phase&&now_ns()>=release_at){
        dispatching=1;int result=drive_hit(root,0,0,point);dispatching=0;phase=0;
        gui_log("GUI_HIT_TEST up=%d zoom=%d",result,a5_zoom());refresh_ui(1);return;
    }
    if(phase)return;
    char path[160],text[64];snprintf(path,sizeof(path),A5_RUN "/ui-hit-%ld",(long)getpid());
    int fd=open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return;
    ssize_t n=read(fd,text,sizeof(text)-1);close(fd);unlink(path);if(n<=0)return;text[n]=0;
    int x,y;char extra;if(sscanf(text,"%d %d %c",&x,&y,&extra)!=2)return;
    root=get_root(owned_page);if(!root)root=aspect_app;
    if(!root)return;Slot b=get_bounds(root);
    int w=(int32_t)(uintptr_t)b.b-(int32_t)(uintptr_t)b.a,h=(int32_t)((uintptr_t)b.b>>32)-(int32_t)((uintptr_t)b.a>>32);
    if(x<0||y<0||x>=w||y>=h)return;
    point=pack_point(x,y);phase=1;dispatching=1;int result=drive_hit(root,1,0,point);dispatching=0;release_at=now_ns()+120000000ULL;
    gui_log("GUI_HIT_TEST down=%d x=%d y=%d",result,x,y);
}

int EwBspGetTouchEvent(uint32_t *kind,uint32_t *point,uint32_t *finger) {
    int (*real)(uint32_t*,uint32_t*,uint32_t*)=dlsym(RTLD_NEXT,"EwBspGetTouchEvent");
    if(!real)return -1;
    int rc=real(kind,point,finger);
    if(gui_ready&&rc==0&&kind&&point&&finger&&access(A5_RUN "/diagnostics-enabled",F_OK)==0)
        gui_log("GUI_BSP_TOUCH kind=%u point=%u,%u finger=%u",*kind,point[0],point[1],*finger);
    return rc;
}

void EwNotifyRefObservers(void *ref,uint32_t flags) {
    if(!real_notify)real_notify=dlsym(RTLD_NEXT,"EwNotifyRefObservers");
    /* EwRef's private layout is deliberately not decoded. Only one known
     * GUI capability byte is held at 1 in our supported L-photo mode, before
     * the native observers run. No camera-service zoom state is changed. */
    if(gui_ready&&on_ui_thread()&&gui_photo_zoom()&&gui_power_allows("notify_capability"))
        *((uint8_t*)camera_object+0x271f)=1;
    if(real_notify)real_notify(ref,flags);
}

int camera_set_zoom_control(void *device,const void *value) {
    int (*real)(void*,const void*)=dlsym(RTLD_NEXT,"camera_set_zoom_control");
    if(gui_ready&&gui_photo_zoom()&&gui_power_allows("native_zoom_control")) {gui_log("GUI_NATIVE_ZOOM_BLOCKED own_2x_state_only");return 0;}
    return real?real(device,value):-1015;
}
