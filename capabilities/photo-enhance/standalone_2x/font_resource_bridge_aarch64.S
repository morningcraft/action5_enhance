/* ABI-only EwLoadResource entry bridge.  The target function takes x0/x1;
 * x2/x3 are observation-only additions for the scoped C policy helper. */
    .text
    .align  2
    .global EwLoadResource
    .type   EwLoadResource, %function
EwLoadResource:
    bti     c
    mov     x2, x30                 // caller's LR before the tail branch
    mov     x3, x19                 // RefreshFont's saved self, when present
    b       a5_gui_load_resource_scoped
    .size   EwLoadResource, .-EwLoadResource

    /* No PLT hop: the in-image scoped helper is required at link time. */
    .hidden a5_gui_load_resource_scoped

    .section .note.GNU-stack,"",%progbits
