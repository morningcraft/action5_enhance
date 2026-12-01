#!/usr/bin/env bash
#
# Build the Action 5 Workbench Android APK with the local, pinned toolchain.
#
# The shared frontend in `workbench/web` (or a built `dist/web-dist`) is copied
# into `app/src/main/assets/web` first, so the APK always contains exactly the
# bytes the macOS build serves.  Nothing outside `workbench/android`,
# `dist/android` and this build directory is written.
#
# Usage:
#   ./build.sh                     # offline build + JVM USB unit tests
#   A5_GRADLE_OFFLINE=0 ./build.sh # allow Gradle to resolve missing dependencies
#   A5_SKIP_TESTS=1 ./build.sh     # skip the JVM unit tests
#
# Environment overrides (defaults are this machine's local toolchain):
#   JAVA_HOME, ANDROID_HOME, GRADLE_BIN, GRADLE_USER_HOME, A5_WEB_DIST
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

JAVA_HOME="${JAVA_HOME:-/Users/raven/tools/jdk-21.0.12.1+1/Contents/Home}"
ANDROID_HOME="${ANDROID_HOME:-/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk}"
GRADLE_BIN="${GRADLE_BIN:-/Users/raven/dev/lumix_reverse/vendor/android-toolchain/gradle-8.13/bin/gradle}"
VENDOR_GRADLE_HOME="${VENDOR_GRADLE_HOME:-/Users/raven/dev/lumix_reverse/vendor/android-toolchain/gradle-user-home}"
OFFLINE="${A5_GRADLE_OFFLINE:-1}"
SKIP_TESTS="${A5_SKIP_TESTS:-0}"
export JAVA_HOME
export ANDROID_HOME

# The vendor Gradle home carries AGP 8.13.2, Kotlin 2.2.21, JUnit 4.13.2 and the
# Kotlin compiler, which makes the default build fully offline.
if [[ -z "${GRADLE_USER_HOME:-}" && -d "$VENDOR_GRADLE_HOME" ]]; then
  export GRADLE_USER_HOME="$VENDOR_GRADLE_HOME"
fi

fail() {
  echo "错误：$*" >&2
  exit 1
}

[[ -x "$JAVA_HOME/bin/java" ]] || fail "找不到 JDK：$JAVA_HOME/bin/java"
[[ -x "$GRADLE_BIN" ]] || fail "找不到 Gradle：$GRADLE_BIN"
[[ -d "$ANDROID_HOME/platforms/android-36" ]] || fail "找不到 android-36 SDK：$ANDROID_HOME"
[[ -d "$ANDROID_HOME/build-tools/35.0.0" ]] || fail "找不到 build-tools/35.0.0：$ANDROID_HOME"

echo "== Action 5 Workbench · Android build =="
echo "JAVA_HOME        : $JAVA_HOME"
echo "ANDROID_HOME     : $ANDROID_HOME"
echo "GRADLE           : $GRADLE_BIN"
echo "GRADLE_USER_HOME : ${GRADLE_USER_HOME:-<default>}"
echo "offline          : $OFFLINE"

# 1. Copy the platform-neutral frontend into APK assets.
WEB_DIST="${A5_WEB_DIST:-$ROOT_DIR/dist/web-dist}"
if [[ -f "$WEB_DIST/index.html" ]]; then
  WEB_SOURCE="$WEB_DIST"
  WEB_ORIGIN="dist/web-dist"
elif [[ -f "$ROOT_DIR/workbench/web/index.html" ]]; then
  WEB_SOURCE="$ROOT_DIR/workbench/web"
  WEB_ORIGIN="workbench/web"
else
  fail "找不到共享前端：$WEB_DIST 或 $ROOT_DIR/workbench/web"
fi
ASSET_WEB="$SCRIPT_DIR/app/src/main/assets/web"
rm -rf "$ASSET_WEB"
mkdir -p "$ASSET_WEB"
for name in index.html app.js style.css; do
  [[ -f "$WEB_SOURCE/$name" ]] || fail "共享前端缺少 $name：$WEB_SOURCE"
  cp "$WEB_SOURCE/$name" "$ASSET_WEB/$name"
done
if [[ -f "$WEB_SOURCE/manifest.json" ]]; then
  cp "$WEB_SOURCE/manifest.json" "$ASSET_WEB/manifest.json"
fi
echo "web 前端来源    : $WEB_ORIGIN"
if command -v shasum >/dev/null 2>&1; then
  shasum -a 256 "$ASSET_WEB/index.html" "$ASSET_WEB/app.js" "$ASSET_WEB/style.css" | sed 's/^/  asset sha256  /'
fi

# 2. Point AGP at the pinned SDK.
printf 'sdk.dir=%s\n' "$ANDROID_HOME" > "$SCRIPT_DIR/local.properties"

cd "$SCRIPT_DIR"
mkdir -p "$SCRIPT_DIR/build"
LOG="$SCRIPT_DIR/build/gradle-$(date +%Y%m%d-%H%M%S).log"
GRADLE_ARGS=(--console=plain)
if [[ "$OFFLINE" == "1" ]]; then
  GRADLE_ARGS+=(--offline)
fi

# 3. JVM unit tests for the pure USB classification rules (no emulator needed).
if [[ "$SKIP_TESTS" != "1" ]]; then
  echo "== gradle testDebugUnitTest =="
  if ! "$GRADLE_BIN" "${GRADLE_ARGS[@]}" testDebugUnitTest 2>&1 | tee -a "$LOG"; then
    echo "单元测试失败；离线依赖缺失时可先检查 GRADLE_USER_HOME，或 A5_SKIP_TESTS=1 只做构建。" >&2
    exit 1
  fi
fi

# 4. Build the debug APK.
echo "== gradle assembleDebug =="
if ! "$GRADLE_BIN" "${GRADLE_ARGS[@]}" assembleDebug 2>&1 | tee -a "$LOG"; then
  echo "构建失败。若为依赖缺失，去掉 --offline 重试：A5_GRADLE_OFFLINE=0 $0" >&2
  echo "gradle 日志：$LOG" >&2
  exit 1
fi

APK="$SCRIPT_DIR/app/build/outputs/apk/debug/app-debug.apk"
[[ -f "$APK" ]] || fail "assembleDebug 成功但找不到 APK：$APK"

# 5. Publish the versioned artifact.
mkdir -p "$ROOT_DIR/dist/android"
OUT="$ROOT_DIR/dist/android/Action5Workbench-2026-12-01-cp2.apk"
cp "$APK" "$OUT"

if command -v shasum >/dev/null 2>&1; then
  DIGEST="$(shasum -a 256 "$OUT" | awk '{print $1}')"
else
  DIGEST="$(sha256sum "$OUT" | awk '{print $1}')"
fi
BYTES="$(wc -c < "$OUT" | tr -d ' ')"

echo
echo "== 构建产物 =="
echo "APK      : $OUT"
echo "大小     : $BYTES bytes ($((BYTES / 1024)) KiB)"
echo "SHA-256  : $DIGEST"
echo "gradle 日志：$LOG"

# 6. Verify APK identity, launcher activity and packaged frontend.
AAPT="$ANDROID_HOME/build-tools/35.0.0/aapt"
AAPT2="$ANDROID_HOME/build-tools/35.0.0/aapt2"
if [[ -x "$AAPT" ]]; then
  BADGING="$("$AAPT" dump badging "$OUT")"
elif [[ -x "$AAPT2" ]]; then
  BADGING="$("$AAPT2" dump badging "$OUT")"
else
  fail "找不到 aapt/aapt2，无法读取 APK badging"
fi
echo
echo "== aapt badging（节选） =="
printf '%s\n' "$BADGING" | grep -E "^(package|sdkVersion|targetSdkVersion|application-label|launchable-activity|uses-feature)" | head -n 12
grep -q "package: name='dev.action5.workbench'" <<<"$BADGING" || fail "APK package 名不是 dev.action5.workbench"
grep -q "launchable-activity: name='dev.action5.workbench.MainActivity'" <<<"$BADGING" \
  || fail "APK 缺少 MainActivity 启动入口"

ASSETS_LISTING="$(unzip -l "$OUT" | grep -E 'assets/web/(index\.html|app\.js|style\.css)' || true)"
echo
echo "== APK assets 检查 =="
printf '%s\n' "$ASSETS_LISTING"
[[ -n "$ASSETS_LISTING" ]] || fail "APK 内缺少 assets/web 静态前端"
grep -q "assets/web/index.html" <<<"$ASSETS_LISTING" || fail "APK 内缺少 assets/web/index.html"
unzip -p "$OUT" assets/web/index.html | grep -q "WORKBENCH_SESSION" \
  || fail "assets/web/index.html 缺少 WORKBENCH_SESSION 占位符"
echo "index.html 含 WORKBENCH_SESSION 占位符：OK"

echo
echo "构建与校验完成。"
