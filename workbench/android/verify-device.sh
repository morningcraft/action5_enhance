#!/usr/bin/env bash
#
# Optional on-device API check for an ALREADY INSTALLED Action 5 Workbench APK.
#
# This script does not install anything, does not touch the camera and does not
# change phone settings.  It only:
#   1. restarts the workbench app on the phone,
#   2. reads the loopback port from `adb logcat` (tag `A5_WORKBENCH_URL`),
#   3. forwards a local port with `adb forward`,
#   4. fetches `/`, `/api/capabilities`, `/api/state`, `/api/prepare`,
#      `/api/prepare/usb-state` and validates the shared contract JSON.
#
# The session token check is exercised with a bad token; write routes are not
# invoked.  `/api/shutdown` is skipped because it closes the app.
#
# Usage:
#   ./verify-device.sh                # first/only connected device
#   ./verify-device.sh 3e273ad6       # explicit adb serial
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ANDROID_HOME="${ANDROID_HOME:-/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk}"
ADB="${ADB:-$ANDROID_HOME/platform-tools/adb}"
PACKAGE="dev.action5.workbench"
ACTIVITY="$PACKAGE/.MainActivity"
LOCAL_PORT="${A5_FORWARD_PORT:-47831}"

fail() {
  echo "错误：$*" >&2
  exit 1
}

[[ -x "$ADB" ]] || fail "找不到 adb：$ADB（可用 ADB=... 覆盖）"
command -v curl >/dev/null 2>&1 || fail "找不到 curl"
command -v python3 >/dev/null 2>&1 || fail "找不到 python3"

ADB_CMD=("$ADB")
if [[ "${1:-}" != "" ]]; then
  ADB_CMD+=("-s" "$1")
fi

echo "== 已连接设备 =="
"${ADB_CMD[@]}" devices

if ! "${ADB_CMD[@]}" shell pm path "$PACKAGE" >/dev/null 2>&1; then
  echo
  echo "APK 未安装（$PACKAGE）。本脚本不负责安装；请由 lead 先执行："
  echo "  ${ADB} install -r dist/android/Action5Workbench-2026-12-01-cp2.apk"
  exit 2
fi

TMP_DIR="$(mktemp -d)"
cleanup() {
  "${ADB_CMD[@]}" forward --remove "tcp:$LOCAL_PORT" >/dev/null 2>&1 || true
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

echo
echo "== 重启应用以取得本次启动的 loopback 端口 =="
"${ADB_CMD[@]}" logcat -c >/dev/null 2>&1 || true
"${ADB_CMD[@]}" shell am force-stop "$PACKAGE" >/dev/null 2>&1 || true
"${ADB_CMD[@]}" shell am start -n "$ACTIVITY" >/dev/null
sleep 2

URL_LINE="$("${ADB_CMD[@]}" logcat -d -s Action5Workbench:I 2>/dev/null \
  | grep -o 'A5_WORKBENCH_URL=http://127\.0\.0\.1:[0-9]*/' | tail -n 1 || true)"
[[ -n "$URL_LINE" ]] || fail "logcat 里没有 A5_WORKBENCH_URL；应用可能启动失败或日志已被清空"
DEVICE_PORT="$(sed -E 's#.*:([0-9]+)/#\1#' <<<"$URL_LINE")"
[[ "$DEVICE_PORT" =~ ^[0-9]+$ ]] || fail "无法解析设备端端口：$URL_LINE"
echo "${URL_LINE}（设备端端口 $DEVICE_PORT）"

echo
echo "== adb forward tcp:$LOCAL_PORT -> tcp:$DEVICE_PORT =="
"${ADB_CMD[@]}" forward --remove "tcp:$LOCAL_PORT" >/dev/null 2>&1 || true
"${ADB_CMD[@]}" forward "tcp:$LOCAL_PORT" "tcp:$DEVICE_PORT" >/dev/null

BASE="http://127.0.0.1:$LOCAL_PORT"
# adb forward is a raw TCP proxy: the request reaches the phone through
# loopback, but the Host header must still name the device-side port.
HOST_HEADER="Host: 127.0.0.1:$DEVICE_PORT"

curl -sS -H "$HOST_HEADER" "$BASE/" -o "$TMP_DIR/index.html"
TOKEN="$(sed -n 's/.*<meta name="a5-session" content="\([0-9a-f]\{48\}\)">.*/\1/p' \
  "$TMP_DIR/index.html" | head -n 1)"
[[ ${#TOKEN} -eq 48 ]] || fail "页面没有注入 48 位会话令牌（session token）"
echo "会话令牌：${TOKEN:0:8}…（48 hex）"

api() {
  # api <path> <output-file> [extra curl args...]
  local path="$1" out="$2"
  shift 2
  curl -sS -H "$HOST_HEADER" -H "x-a5-session: $TOKEN" "$@" "$BASE$path" -o "$out"
}

api "/api/capabilities" "$TMP_DIR/capabilities.json"
api "/api/state" "$TMP_DIR/state.json"
api "/api/prepare" "$TMP_DIR/prepare.json"
api "/api/prepare/usb-state" "$TMP_DIR/usb-state.json"

echo
echo "== /api/capabilities =="
python3 -m json.tool "$TMP_DIR/capabilities.json" | head -n 24
echo
echo "== /api/prepare（节选） =="
python3 - "$TMP_DIR/prepare.json" <<'PY'
import json, sys
prepare = json.load(open(sys.argv[1], encoding="utf-8"))
print(json.dumps({
    "contract_version": prepare.get("contract_version"),
    "inventory.mode": prepare.get("inventory", {}).get("mode"),
    "state": prepare.get("state"),
    "usb_state": prepare.get("usb_state"),
    "data_guard": prepare.get("data_guard"),
    "extensions_installed": prepare.get("extensions_installed"),
}, ensure_ascii=False, indent=2))
PY

echo
echo "== 会话与能力路由校验 =="
BAD_STATUS="$(curl -sS -o "$TMP_DIR/bad-session.json" -w '%{http_code}' \
  -H "$HOST_HEADER" -H "x-a5-session: 000000000000000000000000000000000000000000000000" \
  "$BASE/api/capabilities")"
UNKNOWN_STATUS="$(curl -sS -o "$TMP_DIR/unknown-route.json" -w '%{http_code}' \
  -H "$HOST_HEADER" -H "x-a5-session: $TOKEN" "$BASE/api/no-such-route")"
UNLOCK_STATUS="$(curl -sS -o "$TMP_DIR/unlock.json" -w '%{http_code}' \
  -H "$HOST_HEADER" -H "x-a5-session: $TOKEN" -H "content-type: application/json" \
  -d '{}' "$BASE/api/prepare/unlock")"
DIAG_STATUS="$(curl -sS -o "$TMP_DIR/diagnostics.json" -w '%{http_code}' \
  -H "$HOST_HEADER" -H "x-a5-session: $TOKEN" -H "content-type: application/json" \
  -d '{"schema":1,"source":"verify-device.sh"}' "$BASE/api/diagnostics")"
echo "错误会话         : HTTP $BAD_STATUS"
echo "未知路由         : HTTP $UNKNOWN_STATUS"
echo "prepare/unlock   : HTTP $UNLOCK_STATUS"
echo "POST diagnostics : HTTP $DIAG_STATUS"

python3 - "$TMP_DIR" "$BAD_STATUS" "$UNKNOWN_STATUS" "$UNLOCK_STATUS" "$DIAG_STATUS" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
bad_status = sys.argv[2]
unknown_status = sys.argv[3]
unlock_status = sys.argv[4]
diag_status = sys.argv[5]

errors = []


def check(condition, message):
    if not condition:
        errors.append(message)


def load(name):
    return json.loads((root / name).read_text(encoding="utf-8"))


capabilities = load("capabilities.json")
state = load("state.json")
prepare = load("prepare.json")
usb_state = load("usb-state.json")

expected_capabilities = {
    "flash": False,
    "edl": False,
    "adb": False,
    "packageImport": False,
    "packageInstall": False,
    "nativeExtension": False,
    "shutdown": True,
    "fileImport": True,
    "diagnosticsExport": True,
    "download": False,
    "clipboard": False,
    "screenAlwaysOn": True,
    "usbPermissionPrompt": True,
}

# /api/capabilities
check(capabilities.get("contract_version") == 1, "capabilities.contract_version != 1")
check(capabilities.get("platform") == "android", "capabilities.platform != android")
check(isinstance(capabilities.get("app_version"), str) and capabilities["app_version"],
      "capabilities.app_version 缺失")
actual_capabilities = capabilities.get("capabilities") or {}
check(actual_capabilities == expected_capabilities,
      f"capabilities 不符合 contract.json android 默认值: {actual_capabilities}")

# /api/state
check(state.get("contract_version") == 1, "state.contract_version != 1")
check(state.get("mode") == "android", "state.mode != android")
check(state.get("installed") == {}, "state.installed 应为空对象")
check(state.get("available") == {}, "state.available 应为空对象")
check(state.get("pending") is False, "state.pending 应为 false")
check((state.get("native") or {}).get("supported") is False, "state.native.supported 应为 false")

# /api/prepare
check(prepare.get("contract_version") == 1, "prepare.contract_version != 1")
inventory = prepare.get("inventory") or {}
check(inventory.get("mode") == "android", "prepare.inventory.mode != android")
check(isinstance(inventory.get("usb"), list), "prepare.inventory.usb 不是数组")
check(inventory.get("edl") == [], "prepare.inventory.edl 应为空数组")
phase = (prepare.get("state") or {}).get("phase")
check(phase in {"ordinary", "edl", "absent", "multiple"}, f"prepare.state.phase 非法: {phase}")
check(isinstance((prepare.get("state") or {}).get("serial"), str), "prepare.state.serial 应为字符串")
device_usb = prepare.get("usb_state") or {}
check(device_usb.get("state") in {"dji-normal-no-adb", "edl-9008", "qdl-900e", "usb-other", "absent"},
      f"prepare.usb_state.state 非法: {device_usb.get('state')}")
for key in ("state", "message", "authorization_hint"):
    check(isinstance(device_usb.get(key), str), f"prepare.usb_state.{key} 应为字符串")
materials = prepare.get("materials") or {}
check(materials == {"ready": False, "ready_for_default": False, "ready_for_full": False},
      f"prepare.materials 不正确: {materials}")
check(prepare.get("dependencies") == {"pyusb": False, "edlclient": False, "adb": False},
      f"prepare.dependencies 不正确: {prepare.get('dependencies')}")
check((prepare.get("restore") or {}).get("available") is False, "prepare.restore.available 应为 false")
check(prepare.get("routes") == [], "prepare.routes 应为空数组")
check(prepare.get("route_change_allowed") is False, "prepare.route_change_allowed 应为 false")
check((prepare.get("data_guard") or {}).get("status") == "unknown", "prepare.data_guard.status != unknown")
check(prepare.get("extensions_installed") is None, "prepare.extensions_installed 应为 null")
for forbidden in ("restore_pending", "boot_session", "boot_verification", "preparation_result"):
    check(forbidden not in prepare, f"prepare 不应返回 {forbidden}（会让页面误判恢复等待）")
for entry in inventory.get("usb") or []:
    for key in ("vid", "pid", "product", "serial"):
        check(key in entry, f"inventory.usb 条目缺少 {key}: {entry}")

# /api/prepare/usb-state
check((usb_state.get("usb_state") or {}).get("state") in
      {"dji-normal-no-adb", "edl-9008", "qdl-900e", "usb-other", "absent"},
      "prepare/usb-state.usb_state.state 非法")

# Error shape and capability gating.
bad_session = load("bad-session.json")
check(bad_status == "403", f"错误会话应返回 403，实际 {bad_status}")
check(bad_session.get("code") == "invalid_session", f"错误会话 code 应为 invalid_session: {bad_session}")
check(bad_session.get("contract_version") == 1, "错误会话缺少 contract_version=1")

unknown_route = load("unknown-route.json")
check(unknown_status == "404", f"未知路由应返回 404，实际 {unknown_status}")
check(unknown_route.get("code") == "route_unavailable", f"未知路由 code 应为 route_unavailable: {unknown_route}")

unlock = load("unlock.json")
check(unlock_status == "404", f"prepare/unlock 在 Android 应返回 404，实际 {unlock_status}")
check(unlock.get("code") == "capability_unavailable",
      f"prepare/unlock code 应为 capability_unavailable: {unlock}")

diagnostics = load("diagnostics.json")
check(diag_status == "200", f"POST /api/diagnostics 应返回 200，实际 {diag_status}")
check(diagnostics.get("ok") is True, f"diagnostics.ok 应为 true: {diagnostics}")
check(diagnostics.get("name", "").startswith("action5-workbench-diagnostics-"),
      f"diagnostics.name 不正确: {diagnostics.get('name')}")
check(bool(diagnostics.get("path")), "diagnostics.path 缺失")

if errors:
    print("\n校验失败：")
    for error in errors:
        print(" - " + error)
    sys.exit(1)

print("\n校验通过：capabilities/state/prepare/usb-state/错误形状/能力路由/诊断写入均符合 contract v1。")
print(f"USB 状态：{device_usb.get('state')} · phase={phase} · serial={((prepare.get('state') or {}).get('serial') or '-')}")
print(f"诊断文件：{diagnostics.get('name')}")
PY

echo
echo "提示：/api/shutdown 未调用（会关闭应用）。"
