#ifndef A5_FOUNDATION_SLOTS_H
#define A5_FOUNDATION_SLOTS_H
#include "a5_capability.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Foundation-owned forwarding API. This is not a third-party hook ABI.
 * Open/close are control-plane calls. Calls on a busy session return EBUSY.
 * Every error leaves source data and caller outputs unchanged (out_size=0).
 */
typedef struct A5FoundationSession A5FoundationSession;
A5FoundationSession *a5_foundation_open(const char *socket_path);
void a5_foundation_close(A5FoundationSession *session);
int a5_foundation_jpeg(A5FoundationSession *, A5JpegRequest *);
int a5_foundation_preview(A5FoundationSession *, A5PreviewRequest *);
int a5_foundation_geometry(A5FoundationSession *, const A5GeometryRequest *, A5GeometryResult *);
int a5_foundation_command(A5FoundationSession *, const char *, const char *, char *, size_t);
int a5_foundation_gui(A5FoundationSession *, const A5GuiContext *);
int a5_foundation_jpeg_budget(A5FoundationSession *, A5JpegRequest *, unsigned milliseconds);
int a5_foundation_gui_model(A5FoundationSession *, const char *package_id, const char *input_json,
                            char *output_json, size_t output_capacity, int is_event);
/* GUI models are bounded data only. No opaque GUI address reaches a worker. */
#ifdef __cplusplus
}
#endif
#endif
