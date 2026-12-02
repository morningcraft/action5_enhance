/*
 * ABI bridge for an interposed GLib variadic signal emitter.
 *
 * The dispatcher gets the four arguments used by the front-mirror action
 * signal plus the original caller LR.  It returns NULL when it consumed that
 * call, or the genuine variadic emitter address otherwise.  The latter path
 * tail-branches after restoring the complete incoming AAPCS64 argument
 * register set; stack varargs remain at the original caller SP throughout.
 */

    .text
    .align  2
    .global g_signal_emit_by_name
    .type   g_signal_emit_by_name, %function
    .hidden a5_front_signal_dispatch
    .extern a5_front_signal_dispatch

/*
 * Frame layout (224 bytes, 16-byte aligned):
 *   0..71    x0..x8
 *   72       original x30
 *   80..207  q0..q7
 *   216      native target returned by the dispatcher
 */
g_signal_emit_by_name:
    .cfi_startproc
    hint    #34                         // bti c
    sub     sp, sp, #224
    .cfi_def_cfa_offset 224

    stp     x0, x1, [sp, #0]
    stp     x2, x3, [sp, #16]
    stp     x4, x5, [sp, #32]
    stp     x6, x7, [sp, #48]
    str     x8, [sp, #64]
    str     x30, [sp, #72]
    .cfi_offset x30, -152
    stp     q0, q1, [sp, #80]
    stp     q2, q3, [sp, #112]
    stp     q4, q5, [sp, #144]
    stp     q6, q7, [sp, #176]

    /* a5_front_signal_dispatch(object, signal, sample, return_ptr, callerLR) */
    ldp     x0, x1, [sp, #0]
    ldp     x2, x3, [sp, #16]
    ldr     x4, [sp, #72]
    bl      a5_front_signal_dispatch
    cbz     x0, .Lhandled

    str     x0, [sp, #216]

    /* Restore every register that may carry a variadic argument. */
    ldp     q0, q1, [sp, #80]
    ldp     q2, q3, [sp, #112]
    ldp     q4, q5, [sp, #144]
    ldp     q6, q7, [sp, #176]
    ldp     x0, x1, [sp, #0]
    ldp     x2, x3, [sp, #16]
    ldp     x4, x5, [sp, #32]
    ldp     x6, x7, [sp, #48]
    ldr     x8, [sp, #64]
    ldr     x16, [sp, #216]
    ldr     x30, [sp, #72]
    add     sp, sp, #224
    br      x16                         // tail-call: original stack args stay intact

.Lhandled:
    ldr     x30, [sp, #72]
    add     sp, sp, #224
    ret
    .cfi_endproc
    .size   g_signal_emit_by_name, .-g_signal_emit_by_name

#ifdef A5_SIGNAL_BRIDGE_TEST
/* Call the bridge with a deterministic mixed variadic register/stack image.
 * x8 is an indirect-result register under AAPCS64, not a ninth GP argument;
 * this wrapper sets it explicitly so the bridge's x8 preservation is tested. */
    .align  2
    .global fake_bridge_passthrough
    .type   fake_bridge_passthrough, %function
    .extern test_gp_values
    .extern test_x8_sentinel
    .extern test_fp_values
    .extern test_passthrough_signal
fake_bridge_passthrough:
    hint    #34                         // bti c
    sub     sp, sp, #80
    str     x30, [sp, #64]
    movz    x0, #0x1111, lsl #16
    adrp    x1, test_passthrough_signal
    add     x1, x1, :lo12:test_passthrough_signal
    movz    x2, #0x2222, lsl #16
    movz    x3, #0x3333, lsl #16

    adrp    x9, test_gp_values
    add     x9, x9, :lo12:test_gp_values
    ldp     x4, x5, [x9, #0]
    ldp     x6, x7, [x9, #16]
    ldr     x10, [x9, #32]
    str     x10, [sp, #0]
    ldr     x10, [x9, #40]
    str     x10, [sp, #8]
    ldr     x10, [x9, #48]
    str     x10, [sp, #16]
    ldr     x10, [x9, #56]
    str     x10, [sp, #24]
    ldr     x10, [x9, #64]
    str     x10, [sp, #32]
    ldr     x10, [x9, #72]
    str     x10, [sp, #40]
    adrp    x10, test_x8_sentinel
    ldr     x8, [x10, :lo12:test_x8_sentinel]

    adrp    x9, test_fp_values
    add     x9, x9, :lo12:test_fp_values
    ldr     d0, [x9, #0]
    ldr     d1, [x9, #8]
    ldr     d2, [x9, #16]
    ldr     d3, [x9, #24]
    ldr     d4, [x9, #32]
    ldr     d5, [x9, #40]
    ldr     d6, [x9, #48]
    ldr     d7, [x9, #56]
    ldr     d16, [x9, #64]
    str     d16, [sp, #48]
    ldr     d17, [x9, #72]
    str     d17, [sp, #56]
    bl      g_signal_emit_by_name
    ldr     x30, [sp, #64]
    add     sp, sp, #80
    ret
    .size   fake_bridge_passthrough, .-fake_bridge_passthrough

/* Test-only native target: capture its incoming ABI state without involving
 * GLib.  Its entry ABI is the same void variadic ABI expected by the bridge. */
    .align  2
    .global fake_native_target
    .type   fake_native_target, %function
fake_native_target:
    hint    #34                         // bti c
    adrp    x9, fake_target_hits
    add     x9, x9, :lo12:fake_target_hits
    ldr     w10, [x9]
    add     w10, w10, #1
    str     w10, [x9]

    adrp    x9, fake_gp_regs
    add     x9, x9, :lo12:fake_gp_regs
    stp     x0, x1, [x9, #0]
    stp     x2, x3, [x9, #16]
    stp     x4, x5, [x9, #32]
    stp     x6, x7, [x9, #48]
    str     x8, [x9, #64]

    adrp    x9, fake_fp_regs
    add     x9, x9, :lo12:fake_fp_regs
    stp     q0, q1, [x9, #0]
    stp     q2, q3, [x9, #32]
    stp     q4, q5, [x9, #64]
    stp     q6, q7, [x9, #96]

    adrp    x9, fake_stack_words
    add     x9, x9, :lo12:fake_stack_words
    ldp     x10, x11, [sp, #0]
    stp     x10, x11, [x9, #0]
    ldp     x10, x11, [sp, #16]
    stp     x10, x11, [x9, #16]
    ldp     x10, x11, [sp, #32]
    stp     x10, x11, [x9, #32]
    ldp     x10, x11, [sp, #48]
    stp     x10, x11, [x9, #48]
    ldp     x10, x11, [sp, #64]
    stp     x10, x11, [x9, #64]
    ldp     x10, x11, [sp, #80]
    stp     x10, x11, [x9, #80]
    ldp     x10, x11, [sp, #96]
    stp     x10, x11, [x9, #96]
    ldp     x10, x11, [sp, #112]
    stp     x10, x11, [x9, #112]
    ret
    .size   fake_native_target, .-fake_native_target

    .bss
    .align  3
    .global fake_gp_regs
fake_gp_regs:
    .zero   72
    .align  4
    .global fake_fp_regs
fake_fp_regs:
    .zero   128
    .align  3
    .global fake_stack_words
fake_stack_words:
    .zero   128
    .align  2
    .global fake_target_hits
fake_target_hits:
    .zero   4
#endif

    .section .note.GNU-stack,"",%progbits
