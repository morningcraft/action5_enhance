/* AAPCS64 wrappers for non-trivial Android sp<T> results (hidden x8 output). */
    .text
    .align 2

    .global a5_default_service_manager
    .type a5_default_service_manager, %function
a5_default_service_manager:
    bti c
    mov x16, x0             /* indirect tail-call register per AAPCS64 */
    mov x8, x1              /* defaultServiceManager(): sp<IServiceManager> */
    br x16                  /* tail branch: preserve caller's LR */

    .global a5_check_service
    .type a5_check_service, %function
a5_check_service:
    bti c
    mov x16, x0             /* function pointer from IServiceManager vtable */
    mov x0, x1              /* this */
    mov x1, x2              /* const String16& */
    mov x8, x3              /* sp<IBinder> hidden result */
    br x16                  /* tail branch: preserve caller's LR */
