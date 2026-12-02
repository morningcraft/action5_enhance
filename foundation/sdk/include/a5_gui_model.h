#ifndef A5_GUI_MODEL_H
#define A5_GUI_MODEL_H

/*
 * Data-only GUI model extension for ABI 1 capability packages.
 *
 * Include a5_capability.h for the existing ABI constants and capability
 * information.  This optional export is negotiated as sdk.gui_model by
 * Foundation; it does not alter A5CapabilityInfo or any ABI 1 struct.
 * Requests and responses are UTF-8 JSON only.  They must not contain GUI
 * pointers, callback addresses, OEM objects, or executable code.
 *
 * Foundation sends {"schema":"a5-gui-model/v1","kind":"init"} for
 * initialization (budget: 100 ms).  Event requests use the mounted page model
 * and have a 20 ms budget.  The package writes one bounded JSON response to
 * output_json and returns A5_OK, or writes a bounded diagnostic to error.
 */

#include "a5_capability.h"

#ifdef __cplusplus
extern "C" {
#endif

#define A5_GUI_MODEL_API "a5-gui-model/v1"
#define A5_GUI_MODEL_INIT_BUDGET_MS 100u
#define A5_GUI_MODEL_EVENT_BUDGET_MS 20u

int a5_slot_gui_model(const char *request_json, char *output_json,
                      size_t output_size, char *error, size_t error_size);

#ifdef __cplusplus
}
#endif

#endif /* A5_GUI_MODEL_H */
