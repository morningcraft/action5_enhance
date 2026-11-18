#ifndef A5_EW_UI_CAPTURE_H
#define A5_EW_UI_CAPTURE_H

/*
 * GUI-only EmbeddedWizard diagnostics.  This API does not touch camera,
 * Wayland, Weston, viewports, or the on-screen Root update cycle.
 *
 * Call only from dji_gui_on_disp0's already-established GUI thread, after a
 * stock EW signal has returned.  `root` must be the currently live,
 * hash-gated OsmoGuiOsmoApp CoreRoot; `prefix` must be an owned path below
 * /run/a5-2x/ or /data/local/a5-2x/. It writes virtual-dispatch pixels to
 * <prefix>.raw/.json and the generic CoreRoot comparison to
 * <prefix>.generic.raw/.json on success.
 */
int a5_ew_ui_capture(void *root, const char *prefix);

#endif
