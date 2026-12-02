#!/bin/bash
# Host wrapper for the C5 CLI installed by the Action 5 Pro Workbench.

find_adb() {
  local script_dir candidate
  script_dir=$(CDPATH= cd "$(dirname "${BASH_SOURCE[0]}")" && pwd) || return 1
  local candidates=(
    "$script_dir/platform-tools/adb"
    "/opt/homebrew/bin/adb"
    "/usr/local/bin/adb"
    "$HOME/Library/Android/sdk/platform-tools/adb"
    "/usr/local/share/android-sdk/platform-tools/adb"
  )
  for candidate in "${candidates[@]}"; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return
    fi
  done
  command -v adb 2>/dev/null
}

adb=""
serial=""
transport_id=""
c5_args=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    -Adb|-Serial|-TransportId)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        printf 'C5 option %s requires a value.\n' "$1" >&2
        exit 2
      fi
      case "$1" in
        -Adb) adb="$2" ;;
        -Serial) serial="$2" ;;
        -TransportId) transport_id="$2" ;;
      esac
      shift 2
      ;;
    *)
      c5_args+=("$1")
      shift
      ;;
  esac
done

if [ -n "$serial" ] && [ -n "$transport_id" ]; then
  printf '%s\n' 'Choose one of -Serial and -TransportId.' >&2
  exit 2
fi
target=()
if [ -n "$transport_id" ]; then
  if [[ ! "$transport_id" =~ ^[1-9][0-9]*$ ]]; then
    printf '%s\n' '-TransportId requires a positive integer.' >&2
    exit 2
  fi
  target=(-t "$transport_id")
elif [ -n "$serial" ]; then
  target=(-s "$serial")
fi

if [ "${#c5_args[@]}" -eq 0 ]; then
  c5_args=(help)
fi
# ADB joins shell arguments before execution. C5 accepts only command and
# module names and numeric values, so reject shell syntax before sending them.
if [ "${c5_args[0]}" != screenview ]; then
  for arg in "${c5_args[@]}"; do
    if [[ ! "$arg" =~ ^[A-Za-z0-9_-]+$ ]]; then
      printf '%s\n' 'C5 arguments must contain only letters, digits, underscores or hyphens.' >&2
      exit 2
    fi
  done
fi

if [ "${c5_args[0]}" = set_charge ] && [ "${#target[@]}" -eq 0 ] && [ -z "${ANDROID_SERIAL:-}" ]; then
  printf '%s\n' 'set_charge requires -Serial, -TransportId or ANDROID_SERIAL.' >&2
  exit 2
fi

if [ -z "$adb" ]; then
  adb=$(find_adb)
fi
if [ -z "$adb" ] || [ ! -f "$adb" ] || [ ! -x "$adb" ]; then
  printf '%s\n' 'ADB executable missing. Specify its path with -Adb.' >&2
  exit 1
fi
case "$adb" in
  */*) ;;
  *) adb="./$adb" ;;
esac
if [[ "$OSTYPE" == darwin* ]]; then
  export ADB_LIBUSB=0
fi

case "${c5_args[0]}" in
screenview|touch|record|power-off)
  if [ -z "$transport_id" ]; then
    printf '%s\n' '请用 -TransportId 明确指定 USB 相机，连接号可通过 adb devices -l 查询。' >&2
    exit 2
  fi
  usb=$("$adb" devices -l | awk -v wanted="transport_id:$transport_id" '
    $2 == "device" {
      usb = ""; model = 0; transport = 0
      for (i = 3; i <= NF; i++) {
        if ($i ~ /^usb:[A-Za-z0-9.:_-]+$/) usb = substr($i, 5)
        if ($i == "product:qcs8550_ac204") model = 1
        if ($i == wanted) transport = 1
      }
      if (usb != "" && model && transport) { found++; result = usb }
    }
    END { if (found == 1) print result; else exit 1 }
  ') || exit 1
  if [ "${c5_args[0]}" = screenview ]; then
    if [ "${#c5_args[@]}" -ne 3 ]; then
      printf '%s\n' '用法: a5CLI.sh -TransportId ID screenview rear|front OUTPUT.png' >&2
      exit 2
    fi
    script_dir=$(CDPATH= cd "$(dirname "${BASH_SOURCE[0]}")" && pwd) || exit 1
    screen_tool="$script_dir/open_tool/c5_screen.py"
    if [ ! -f "$screen_tool" ]; then
      screen_tool="$script_dir/c5_screen.py"
    fi
    exec python3 "$screen_tool" --adb "$adb" --transport "$transport_id" --usb "$usb" \
      --display "${c5_args[1]}" --output "${c5_args[2]}"
  fi
  ;;
esac

if [ "${c5_args[0]}" = get_status ] && command -v python3 >/dev/null; then
  # Preserve plain output and the ADB exit code when the command fails.
  output=$("$adb" "${target[@]}" shell /data/local/a5-2x/a5CLI/a5CLI "${c5_args[@]}")
  status=$?
  if [ "$status" -ne 0 ]; then
    [ -z "$output" ] || printf '%s\n' "$output"
    exit "$status"
  fi
  printf '%s\n' "$output" | python3 -c 'import json, sys
raw = sys.stdin.read()
try:
    print(json.dumps(json.loads(raw), indent=2, ensure_ascii=False))
except ValueError:
    sys.stdout.write(raw)'
else
  exec "$adb" "${target[@]}" shell /data/local/a5-2x/a5CLI/a5CLI "${c5_args[@]}"
fi
