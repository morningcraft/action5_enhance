#ifndef A5_GUI_STARTUP_LAYOUT_H
#define A5_GUI_STARTUP_LAYOUT_H

#include <stdint.h>

typedef struct {
    uint64_t ready_since;
    uint64_t next_attempt;
    int finished;
    int usb_dialog_open;
} A5GuiStartupLayout;

static inline int a5_gui_startup_layout_note_usb(A5GuiStartupLayout *state, int open) {
    if (state->usb_dialog_open == open) return 0;
    state->usb_dialog_open = open;
    if (open) {
        state->finished = 0;
        state->ready_since = 0;
        state->next_attempt = 0;
    }
    return 1;
}

/* Driven by existing native UI signals. No independent timer or wakeup. */
static inline int a5_gui_startup_layout_due(A5GuiStartupLayout *state,
                                             uint64_t now, int ready) {
    if (state->finished || !now) return 0;
    if (!ready || state->usb_dialog_open) {
        state->ready_since = 0;
        state->next_attempt = 0;
        return 0;
    }
    if (!state->ready_since) state->ready_since = now;
    /* The bounded retry phase belongs to this uninterrupted ready episode,
     * never to process start.  Expiry suppresses only this episode: a later
     * USB/modal/menu interruption opens a fresh 120s window when native idle
     * Liveview genuinely returns.  `finished` remains success-only. */
    if (now - state->ready_since >= 120000000000ULL) {
        return 0;
    }
    if (now - state->ready_since < 2000000000ULL || now < state->next_attempt)
        return 0;
    state->next_attempt = now + 1000000000ULL;
    return 1;
}

#endif
