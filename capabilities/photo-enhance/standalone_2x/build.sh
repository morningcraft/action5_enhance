#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
zig=${ZIG:-zig}
out=${1:-"$here/build"}
base="$here/../yuv_photo_runtime"
common="$here/../../../foundation/runtime"
a5_ab24_flags=()
a5_preview_trial_flags=()
if [[ ${A5_PREVIEW_CACHE_TRIAL:-0} == 1 ]]; then
  a5_preview_trial_flags=(-DA5_PREVIEW_CACHE_TRIAL)
fi
if [[ ${A5_AB24_BRIDGE:-0} == 1 ]]; then
  a5_ab24_flags=(-DA5_AB24_SINK_BRIDGE "$here/../liveview_lut/ab24_sink_bridge_aarch64.S" "$here/../liveview_lut/ab24_buffer.c")
  if [[ ${A5_AB24_POOL:-0} == 1 ]]; then
    a5_ab24_flags+=(-DA5_AB24_BUFFER_POOL)
  fi
  if [[ ${A5_AB24_DAILY:-0} == 1 ]]; then
    a5_ab24_flags+=(-DA5_AB24_DAILY)
  fi
fi
mkdir -p "$out"
"$zig" cc ${A5_STRIP_DEBUG:+-g0} ${A5_STRIP_DEBUG:+-Wl,--strip-debug} -target aarch64-linux-gnu -shared -fPIC -O2 -Wall -Wextra \
  "$here/../photo_lut/photo_lut.c" "$here/../lut3d_runtime/lut3d.c" -lm -pthread -o "$out/libphoto_lut.so"
"$zig" cc ${A5_STRIP_DEBUG:+-g0} ${A5_STRIP_DEBUG:+-Wl,--strip-debug} -target aarch64-linux-gnu -shared -fPIC -O2 -Wall -Wextra -mbranch-protection=standard \
  -I"$base" "$here/native_jpeg_probe.c" "$here/photo_features.c" "$here/lut_catalog.c" "$here/roi_copy.c" "$base/nv12_frame.c" -ldl -pthread -o "$out/liba5_2x_native.so"
"$zig" cc ${A5_STRIP_DEBUG:+-g0} ${A5_STRIP_DEBUG:+-Wl,--strip-debug} -target aarch64-linux-gnu -shared -fPIC -O2 -Wall -Wextra -mbranch-protection=standard \
  -I"$base" -I"$common/../sdk/include" "$here/sdk_bridge.c" "$here/camera_hook.c" "$here/preview_hook.c" "$here/metadata_hook.c" "$here/dng_preview_metadata.c" "$here/photo_lut_metadata.c" "$here/jpeg_return.c" "$here/encoder.c" "$here/photo_features.c" \
  "$base/jpeg_packet.c" "$base/nv12_frame.c" "$here/lut_catalog.c" \
  -DA5_LIVEVIEW_PERSISTENT "$here/../liveview_lut/lv_hook.c" "$here/../liveview_lut/preview_processor.c" \
  ${a5_preview_trial_flags[@]+"${a5_preview_trial_flags[@]}"} \
  ${a5_ab24_flags[@]+"${a5_ab24_flags[@]}"} \
  "$here/../liveview_lut/front_mirror/front_mirror.c" "$here/../liveview_lut/front_mirror/front_signal_aarch64.S" \
  "$here/../lut3d_runtime/lut3d.c" -Wl,-Bsymbolic -ldl -pthread -lm -o "$out/liba5_2x_camera.so"
"$zig" cc ${A5_STRIP_DEBUG:+-g0} ${A5_STRIP_DEBUG:+-Wl,--strip-debug} -target aarch64-linux-gnu -shared -fPIC -O2 -Wall -Wextra -mbranch-protection=standard \
  -I"$common" "$common/engineering_gate.c" "$here/gui_hook.c" "$here/font_resource_bridge_aarch64.S" "$here/photo_lut_menu.c" "$here/ui_probe.c" "$here/ew_ui_capture.c" "$here/lut_catalog.c" "$here/lut_menu_font.c" "$here/photo_features.c" -ldl -pthread -o "$out/liba5_2x_gui.so"
