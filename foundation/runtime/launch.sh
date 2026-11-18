#!/bin/sh
# Foundation selects exactly one implementation per native process.
set -eu
base=/data/local/a5-2x
run=/run/a5-2x
photo=0
if [ -f "$run/enabled" ]; then photo=1; fi
case "$1" in
    qmmf)
        LD_PRELOAD=libqcom_adapter.so
        if [ "$photo" = 1 ]; then LD_PRELOAD="$base/liba5_2x_native.so:$LD_PRELOAD"; fi
        export LD_PRELOAD
        exec /usr/bin/qmmf-server
        ;;
    camera)
        if [ "$photo" = 1 ]; then LD_PRELOAD= /usr/bin/python3 -B "$base/startup_gate.py"; fi
        LD_PRELOAD=libdcam_hook.so:libqcom_adapter.so:libdcam_prod_hook.so
        if [ "$photo" = 1 ]; then LD_PRELOAD="$base/liba5_2x_camera.so:$LD_PRELOAD"; fi
        export LD_PRELOAD
        exec /usr/bin/dji_camera3 -g -u -T
        ;;
    gui|subgui)
        unset A5_DEVTOOLS_UI
        if [ -f "$run/devtools-ui.enabled" ]; then export A5_DEVTOOLS_UI=1; fi
        LD_PRELOAD=libqcom_adapter.so
        if [ "$photo" = 1 ]; then
            LD_PRELOAD="$base/liba5_2x_gui.so:$LD_PRELOAD"
        elif [ -f "$run/foundation-scene.enabled" ]; then
            LD_PRELOAD="$base/foundation/liba5_gui_scene.so:$LD_PRELOAD"
        fi
        export LD_PRELOAD
        if [ "$1" = gui ]; then exec /usr/bin/dji_gui_on_disp0; fi
        exec /usr/bin/dji_gui_on_disp1
        ;;
    *) exit 2 ;;
esac
