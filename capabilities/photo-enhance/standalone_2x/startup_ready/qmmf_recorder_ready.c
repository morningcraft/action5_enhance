/*
 * qmmf_recorder_ready: one-shot, read-only QMMF Binder registration probe.
 *
 * This deliberately never loads libqmmf_recorder_client, never constructs a
 * RecorderClient, and never opens the DJI camera-service client.  Its only
 * Binder operation is IServiceManager::checkService("qmmf_recorder.service").
 *
 * The target's libbinder C++ headers are not in this repository.  The small
 * ABI bridge in qmmf_recorder_ready_aarch64.S handles the target's non-trivial
 * sp<T> return convention.  The target libbinder image is pinned below.  Both
 * the getService neighbour and checkService slot must equal the pinned target
 * image base plus their exact RVAs; otherwise this process refuses.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>

#define SERVICE_NAME "qmmf_recorder.service"
/* SHA-256 of evidence/libbinder.so.0; refresh both pin and evidence together. */
#define PINNED_LIBBINDER_SHA256 "6ffd453fa5c3e11159ceb7df15db9fa591578f5d634dae2afb7abd37165381f6"
#define BPSM_GET_SERVICE_RVA 0x55cb0u
#define BPSM_CHECK_SERVICE_RVA 0x55560u

enum {
  READY = 0,
  MISSING = 3,
  SERVICE_MANAGER_UNAVAILABLE = 4,
  ABI_UNKNOWN = 5,
  USAGE = 64,
};

/* Android String16 is constructed/destructed only by target libutils. */
struct string16_storage {
  void *opaque;
};

typedef void (*string16_ctor_fn)(struct string16_storage *, const char *);
typedef void (*string16_dtor_fn)(struct string16_storage *);
/* These wrappers set AAPCS64 x8 for non-trivial sp<T> return values. */
extern void a5_default_service_manager(void *function, void **out);
extern void a5_check_service(void *function, void *manager,
                             struct string16_storage *name, void **out);

/*
 * Android smart pointers cross a virtual RefBase inheritance boundary.  Do not
 * hand-call decStrong on an interface pointer: the target adjustment thunk is
 * part of the C++ ABI.  A one-shot process exits with _Exit after printing, so
 * the kernel tears down its Binder references without this unsafe shortcut.
 */
static void finish(int code, const char *state, const char *detail) {
  fprintf(code == READY ? stdout : stderr,
          "qmmf-ready state=%s%s%s\n", state,
          detail == NULL ? "" : " detail=", detail == NULL ? "" : detail);
  fflush(code == READY ? stdout : stderr);
  _Exit(code);
}

static void usage(const char *program) {
  fprintf(stderr, "usage: %s [--help]\n", program);
}

int main(int argc, char **argv) {
  if (argc == 2 && strcmp(argv[1], "--help") == 0) {
    usage(argv[0]);
    return 0;
  }
  if (argc != 1) {
    usage(argv[0]);
    return USAGE;
  }

  void *binder = dlopen("libbinder.so.0", RTLD_NOW | RTLD_LOCAL);
  void *utils = dlopen("libutils.so.0", RTLD_NOW | RTLD_LOCAL);
  if (binder == NULL || utils == NULL) {
    fprintf(stderr, "qmmf-ready state=unknown reason=required-library-unavailable\n");
    return ABI_UNKNOWN;
  }

  void *default_sm = dlsym(binder, "_ZN7android21defaultServiceManagerEv");
  string16_ctor_fn string16_ctor = (string16_ctor_fn)dlsym(
      utils, "_ZN7android8String16C1EPKc");
  string16_dtor_fn string16_dtor = (string16_dtor_fn)dlsym(
      utils, "_ZN7android8String16D1Ev");
  if (default_sm == NULL || string16_ctor == NULL || string16_dtor == NULL) {
    fprintf(stderr, "qmmf-ready state=unknown reason=required-symbol-unavailable\n");
    return ABI_UNKNOWN;
  }

  void *manager = NULL;
  a5_default_service_manager(default_sm, &manager);
  if (manager == NULL) {
    finish(SERVICE_MANAGER_UNAVAILABLE, "unknown", "service-manager-unavailable");
  }

  struct string16_storage name = {0};
  string16_ctor(&name, SERVICE_NAME);
  void **vtable = *(void ***)manager;
  Dl_info check_info = {0};
  if (vtable == NULL || vtable[4] == NULL || vtable[5] == NULL ||
      dladdr(vtable[5], &check_info) == 0 || check_info.dli_fbase == NULL ||
      check_info.dli_fname == NULL || strstr(check_info.dli_fname, "libbinder.so.0") == NULL ||
      (uintptr_t)vtable[4] != (uintptr_t)check_info.dli_fbase + BPSM_GET_SERVICE_RVA ||
      (uintptr_t)vtable[5] != (uintptr_t)check_info.dli_fbase + BPSM_CHECK_SERVICE_RVA) {
    string16_dtor(&name);
    finish(ABI_UNKNOWN, "unknown", "pinned-binder-vtable-mismatch");
  }

  void *service = NULL;
  /* libbinder pin: BpServiceManager::checkService, transaction code 2. */
  a5_check_service(vtable[5], manager, &name, &service);
  string16_dtor(&name);

  if (service == NULL) {
    finish(MISSING, "missing", SERVICE_NAME);
  }
  /* "ready" means registered only; it is not Recorder transaction liveness. */
  finish(READY, "registered", SERVICE_NAME);
}
