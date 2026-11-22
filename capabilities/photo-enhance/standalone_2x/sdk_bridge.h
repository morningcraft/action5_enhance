#ifndef A5_PHOTO_SDK_BRIDGE_H
#define A5_PHOTO_SDK_BRIDGE_H
#include <stddef.h>
#include <stdint.h>
/* Foundation-owned hooks. OFF by default; no target enablement in this release. */
/* Control-plane only: drain callbacks before unbinding; never reconnect in frame code. */
int a5_sdk_control_rebind(void);
void a5_sdk_control_detach(void);
void a5_sdk_display_copy(uint8_t *data,size_t size,unsigned width,unsigned height,unsigned display);
void *a5_sdk_jpeg_packet(void *sample,void *buffer);
#endif
