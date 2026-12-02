#!/bin/sh
# c5_status.sh — 返回 A5 (qcs8550_ac204) 的结构化状态 JSON
# 用法: c5_status.sh   (输出一个 JSON 对象)
# 依赖: 设备上 /bin/sh (toybox), root。字段来源见 action5/notes/action5_c5_field_verified.md
#
# 设计原则: 只读,非侵入; 所有字段依赖真机已验证的路径; 单位 mC -> ℃ (/1000)。

set -u

# ---- helper: 避免字段不存在时输出错误,统一转义 ----
# get <path>: 若文件可读则输出其内容,否则空
get() { cat "$1" 2>/dev/null; }
# json_str <v>: 输出可安全嵌入 JSON 双引号的字符串
json_str() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
# num <v>: 去掉空行/空白,留下数字串(无则 0)
num() { printf '%s' "$1" | tr -d ' \n\r' | grep -E '^[0-9]+$' 2>/dev/null || echo 0; }
# num_signed: 允许负号
num_s() { printf '%s' "$1" | tr -d ' \n\r' | grep -E '^-?[0-9]+$' 2>/dev/null || echo 0; }

# ---- helper: mC -> ℃ (整数,四舍五入) ----
c_to_deg() { # 输入 mC 数字,输出 ℃ 两位小数
  local m
  m=$(num "$1")
  printf '%.1f' "$(echo "scale=2; $m/1000" | bc 2>/dev/null)" 2>/dev/null || echo "$m"
}
# 更稳的整数 mC->℃ (避免 bc 缺失): 用 shell 整数除法近似到一位小数
deg() {
  local m sign
  m=$(num_s "$1"); sign="";
  case "$m" in -*) sign="-"; m=${m#-};; esac
  printf '%s%d.%d' "$sign" "$((m/1000))" "$(( (m%1000)/100 ))" 2>/dev/null
  echo
}

# ---- 1. system ----
MODEL="ac204"; SOC="QCS8550"
KERNEL=$(uname -r 2>/dev/null)
UUID=$(getprop persist.product_uuid 2>/dev/null)
DEVINFO="/data/upgrade/device_info.json"
FW=""; LOADER=""
if [ -r "$DEVINFO" ]; then
  FW=$(grep -o '"version"[^,]*' "$DEVINFO" | head -1 | sed 's/.*"version"[[:space:]]*:[[:space:]]*"//; s/"$//')
  LOADER=$(grep -o '"loader"[^,]*' "$DEVINFO" | head -1 | sed 's/.*"loader"[[:space:]]*:[[:space:]]*"//; s/"$//')
fi
[ -z "$FW" ] && FW=$(getprop persist.plt.external_version 2>/dev/null)
BOOTLIST=/blackbox/info/boot_list.json
BOOT_INDEX=""; BOOT_COUNT=0
if [ -r "$BOOTLIST" ]; then
  BOOT_INDEX=$(grep -o '"boot_index"[[:space:]]*:[[:space:]]*[0-9]*' "$BOOTLIST" | tail -1 | sed 's/.*:[[:space:]]*//')
  BOOT_COUNT=$(grep -o '"boot_index"[[:space:]]*:[[:space:]]*[0-9]*' "$BOOTLIST" | wc -l)
fi

# ---- 2. storage ----
# 用 /proc/mounts 判断 emulated/sd 是否真挂载，再 df -k 抓 KB
emul_mounted=0; sd_mounted=0
emul_dev=$(grep -E ' /mnt/media_rw/emulated ' /proc/mounts 2>/dev/null | awk '{print $1}')
sd_dev=$(grep -E ' /mnt/media_rw/sd ' /proc/mounts 2>/dev/null | awk '{print $1}')
[ -n "$emul_dev" ] && emul_mounted=1
[ -n "$sd_dev" ] && sd_mounted=1
emul=$(df -k /mnt/media_rw/emulated 2>/dev/null | awk 'NR==2{print $2" "$3" "$4}')
sd=$(df -k /mnt/media_rw/sd 2>/dev/null | awk 'NR==2{print $2" "$3" "$4}')
emul_total=$(echo "$emul" | awk '{print $1}'); emul_used=$(echo "$emul" | awk '{print $2}'); emul_avail=$(echo "$emul" | awk '{print $3}')
sd_total=$(echo "$sd" | awk '{print $1}'); sd_used=$(echo "$sd" | awk '{print $2}'); sd_avail=$(echo "$sd" | awk '{print $3}')
DCIM=/mnt/media_rw/emulated/DCIM
dcim_mp4=$(find "$DCIM" -type f -iname '*.mp4' 2>/dev/null | wc -l)
dcim_jpg=$(find "$DCIM" -type f -iname '*.jpg' 2>/dev/null | wc -l)
dcim_dng=$(find "$DCIM" -type f -iname '*.dng' 2>/dev/null | wc -l)

# ---- 3. battery ----
BATT=/sys/class/power_supply/battery
batt_cap=$(num "$(get "$BATT/capacity")")
batt_uevent=$(get "$BATT/uevent")
batt_status=$(echo "$batt_uevent" | grep '^POWER_SUPPLY_STATUS=' | cut -d= -f2)
batt_health=$(echo "$batt_uevent" | grep '^POWER_SUPPLY_HEALTH=' | cut -d= -f2)
batt_tech=$(echo "$batt_uevent" | grep '^POWER_SUPPLY_TECHNOLOGY=' | cut -d= -f2)
batt_volt=$(echo "$batt_uevent" | grep '^POWER_SUPPLY_VOLTAGE_NOW=' | cut -d= -f2)
batt_cur=$(echo "$batt_uevent" | grep '^POWER_SUPPLY_CURRENT_NOW=' | cut -d= -f2)
usb_present=$(echo "$batt_uevent" | grep '^POWER_SUPPLY_PRESENT=' | cut -d= -f2)
charge_disable=$(num "$(get /sys/class/qcom-battery/charge_disable)")
# 电池温度用 thermal_zone101 (mC 单位, 更可靠; POWER_SUPPLY_TEMP 单位易混淆)
batt_temp_mC=$(num "$(get /sys/class/thermal/thermal_zone101/temp)")
batt_temp_deg=$(deg "$batt_temp_mC")

# ---- 4. thermal ----
# cpu_zone: 取 type=cpuss-0 的温度 (thermal_zone31 实测为 cpuss-0)
soc_mC=0; soc_zone=""; soc_type=""
for z in /sys/class/thermal/thermal_zone*; do
  t=$(cat "$z/type" 2>/dev/null)
  if [ "$t" = "cpuss-0" ]; then soc_mC=$(num "$(cat "$z/temp" 2>/dev/null)"); soc_zone=${z##*/}; soc_type="$t"; break; fi
done
# 电池温 (thermal_zone101=battery)
batt_zone_mC=0; [ -r /sys/class/thermal/thermal_zone101/temp ] && batt_zone_mC=$(num "$(cat /sys/class/thermal/thermal_zone101/temp 2>/dev/null)")
# 外壳温 (ac204_shelter_therm)
shelter_mC=0
for z in /sys/class/thermal/thermal_zone*; do
  t=$(cat "$z/type" 2>/dev/null)
  if [ "$t" = "ac204_shelter_therm" ]; then shelter_mC=$(num "$(cat "$z/temp" 2>/dev/null)"); break; fi
done
# GPU 平均 (gpuss-*)
gpu_sum=0; gpu_n=0
for z in /sys/class/thermal/thermal_zone*; do
  t=$(cat "$z/type" 2>/dev/null)
  case "$t" in gpuss-*) gpu_sum=$((gpu_sum + $(num "$(cat "$z/temp" 2>/dev/null)"))); gpu_n=$((gpu_n+1));; esac
done
gpu_avg_mC=0; [ "$gpu_n" -gt 0 ] && gpu_avg_mC=$((gpu_sum/gpu_n))
# camera 平均 (camera-*)
cam_sum=0; cam_n=0
for z in /sys/class/thermal/thermal_zone*; do
  t=$(cat "$z/type" 2>/dev/null)
  case "$t" in camera-*) cam_sum=$((cam_sum + $(num "$(cat "$z/temp" 2>/dev/null)"))); cam_n=$((cam_n+1));; esac
done
cam_avg_mC=0; [ "$cam_n" -gt 0 ] && cam_avg_mC=$((cam_sum/cam_n))

soc_deg=$(deg "$soc_mC"); batt_zone_deg=$(deg "$batt_zone_mC"); shelter_deg=$(deg "$shelter_mC")
gpu_deg=$(deg "$gpu_avg_mC"); cam_deg=$(deg "$cam_avg_mC")

# ---- 5. network ----
wlan0_state=$(ip -o link show wlan0 2>/dev/null | grep -o 'state [A-Z]*' | awk '{print $2}')
wlan0_mac=$(ip -o link show wlan0 2>/dev/null | grep -o 'ether [0-9a-f:]*' | awk '{print $2}')
# IP (wlan0 若有 inet)
wlan0_ip=$(ip -o addr show wlan0 2>/dev/null | grep -o 'inet [0-9.]*' | awk '{print $2}')
[ -z "$wlan0_ip" ] && wlan0_ip="none"
wifi_ssid=""; wifi_ssid=$(get /data/misc/wifi/wpa_supplicant.conf 2>/dev/null | grep -o 'ssid="[^"]*"' | head -1 | sed 's/ssid="//; s/"$//')

# ---- 6. camera / services ----
c3=$(systemctl is-active dji_camera3 2>/dev/null)
qmmf=$(systemctl is-active qmmf-server 2>/dev/null)
gui=$(systemctl is-active gui 2>/dev/null)
thermal_svc=$(systemctl is-active thermal-engine 2>/dev/null)
WORK=/data/ms_setting.json
work_mode=$(grep -o '"current_work_mode"[[:space:]]*:[[:space:]]*[0-9]*' "$WORK" 2>/dev/null | sed 's/.*:[[:space:]]*//')
stream_src=$(grep -o '"current_stream_source_type"[[:space:]]*:[[:space:]]*[0-9]*' "$WORK" 2>/dev/null | sed 's/.*:[[:space:]]*//')

# ---- 7. 关键服务健康 ----
# 枚举 dji_*/qmmf-server/thermal-engine 等核心服务
svc_list="dji_camera3 qmmf-server gui thermal-engine dji_network dji_charger dji_blackbox dji_http_server dji_config_store dji_media dji_ftpd dji_sec dji_system dji_upgrade dji_kmsg dji_wireless_mic"
svc_json=""
for s in $svc_list; do
  st=$(systemctl is-active "$s" 2>/dev/null); [ -z "$st" ] && st="missing"
  svc_json="${svc_json}\"$s\":\"$(json_str "$st")\","
done
svc_json=$(printf '%s' "$svc_json" | sed 's/,$//')

# ---- 8. stats/logs ----
recent_cam=$(ls -t /blackbox/camera/ 2>/dev/null | head -5 | sed 's/^/"/; s/$/"/' | paste -sd, - 2>/dev/null)
recent_sys=$(ls -t /blackbox/system/ 2>/dev/null | head -5 | sed 's/^/"/; s/$/"/' | paste -sd, - 2>/dev/null)
[ -z "$recent_cam" ] && recent_cam='""'
[ -z "$recent_sys" ] && recent_sys='""'

TS=$(date +%s000 2>/dev/null)

cat <<EOF
{
  "ts": $TS,
  "system": { "model":"$(json_str "$MODEL")", "soc":"$(json_str "$SOC")", "kernel":"$(json_str "$KERNEL")",
              "fw":"$(json_str "$FW")", "loader":"$(json_str "$LOADER")", "product_uuid":"$(json_str "$UUID")",
              "boot_index":$(num "$BOOT_INDEX"), "boot_count":$(num "$BOOT_COUNT") },
  "storage": { "emulated": { "mounted":$(num "$emul_mounted"), "total_kb":$(num "$emul_total"), "used_kb":$(num "$emul_used"), "avail_kb":$(num "$emul_avail") },
               "sd": { "mounted":$(num "$sd_mounted"), "total_kb":$(num "$sd_total"), "used_kb":$(num "$sd_used"), "avail_kb":$(num "$sd_avail") },
               "dcim_mp4":$(num "$dcim_mp4"), "dcim_jpg":$(num "$dcim_jpg"), "dcim_dng":$(num "$dcim_dng") },
  "battery": { "capacity":$(num "$batt_cap"), "status":"$(json_str "$batt_status")", "health":"$(json_str "$batt_health")",
               "temp_c":"$(json_str "$batt_temp_deg")", "tech":"$(json_str "$batt_tech")",
               "voltage_uv":$(num "$batt_volt"), "current_ua":$(num "$batt_cur"),
               "usb_present":$(num "$usb_present"), "charge_disable":$(num "$charge_disable") },
  "thermal": { "soc_c":"$(json_str "$soc_deg")", "soc_zone":"$(json_str "$soc_zone")", "soc_type":"$(json_str "$soc_type")",
               "battery_c":"$(json_str "$batt_zone_deg")", "shelter_c":"$(json_str "$shelter_deg")",
               "gpu_avg_c":"$(json_str "$gpu_deg")", "camera_avg_c":"$(json_str "$cam_deg")" },
  "network": { "wlan0_state":"$(json_str "$wlan0_state")", "wlan0_ip":"$(json_str "$wlan0_ip")",
               "wlan0_mac":"$(json_str "$wlan0_mac")", "ssid":"$(json_str "$wifi_ssid")" },
  "camera": { "camera3":"$(json_str "$c3")", "qmmf":"$(json_str "$qmmf")", "gui":"$(json_str "$gui")",
              "thermal":"$(json_str "$thermal_svc")", "work_mode":$(num "$work_mode"), "stream_source":$(num "$stream_src") },
  "services": { $svc_json },
  "stats": { "boot_count":$(num "$BOOT_COUNT"), "boot_index":$(num "$BOOT_INDEX"),
             "recent_camera_logs":[$recent_cam], "recent_system_logs":[$recent_sys] }
}
EOF
