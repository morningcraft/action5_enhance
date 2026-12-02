#ifndef A5_FRONT_MIRROR_H
#define A5_FRONT_MIRROR_H
#include <stddef.h>
void a5_front_mark_owned(void *buffer);
void *a5_lv_set_remote_source(void *sample);
enum A5PreviewEndpoint { A5_PREVIEW_LCD = 1, A5_PREVIEW_REMOTE = 2 };
/* Return 1 when the scoped call ran, and write its native result to result. */
__attribute__((visibility("hidden")))
int a5_lv_display_endpoint(void *sample, enum A5PreviewEndpoint keep, int *result);
/* Takes ownership of one GstBuffer reference.  The rear buffer qdata releases
 * it when the matching owned sample dies; callers must not unref on success. */
int a5_front_attach_paired(void *rear_buffer, void *front_buffer);
void *a5_front_mirror_sample(void *sample);
void a5_front_release_sample(void *sample);
int a5_front_mirror_stats(char *text, size_t size);
#endif
