/*
 * GUI-owned power admission policy.
 *
 * This deliberately models only the two native Archway getters that were
 * validated against an object captured from OEM slot registration.  It has no
 * UI, timing or platform dependencies so its fail-closed behaviour can be
 * tested independently of the target executable.
 */
#ifndef A5_GUI_POWER_POLICY_H
#define A5_GUI_POWER_POLICY_H

typedef struct {
    int device_enable;
    int device_running;
} A5GuiPowerState;

typedef enum {
    A5_GUI_POWER_STEADY = 0,
    A5_GUI_POWER_BECAME_BLOCKED,
    A5_GUI_POWER_BECAME_ALLOWED,
} A5GuiPowerTransition;

typedef struct {
    int initialized;
    int allowed;
    unsigned long suppressed;
} A5GuiPowerPolicy;

/* Unknown (-1), transitional, and false values are all denied. */
static int a5_gui_power_allows(A5GuiPowerState state) {
    return state.device_enable == 1 && state.device_running == 1;
}

static A5GuiPowerTransition a5_gui_power_update(A5GuiPowerPolicy *policy,
                                                  A5GuiPowerState state) {
    int allowed = a5_gui_power_allows(state);
    if (!policy->initialized) {
        policy->initialized = 1;
        policy->allowed = allowed;
        return allowed ? A5_GUI_POWER_BECAME_ALLOWED : A5_GUI_POWER_BECAME_BLOCKED;
    }
    if (allowed == policy->allowed) return A5_GUI_POWER_STEADY;
    policy->allowed = allowed;
    return allowed ? A5_GUI_POWER_BECAME_ALLOWED : A5_GUI_POWER_BECAME_BLOCKED;
}

static unsigned long a5_gui_power_note_suppressed(A5GuiPowerPolicy *policy) {
    return ++policy->suppressed;
}

#endif
