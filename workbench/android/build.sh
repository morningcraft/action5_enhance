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
WORKBENCH_VERSION="${A5_VERSION:-}"
RELEASE_DATE="${A5_RELEASE_DATE:-}"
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

# Version and date are release inputs; never guess them (a stale default used
# to overwrite the already-published 0.4.0 artifact with a mislabelled APK).
[[ -n "$WORKBENCH_VERSION" && -n "$RELEASE_DATE" ]] \
  || fail "必须显式设置 A5_VERSION 与 A5_RELEASE_DATE（例：A5_VERSION=0.5.1 A5_RELEASE_DATE=2026-12-07）"
if ! command -v node >/dev/null 2>&1; then
  fail "找不到 node（共享前端重建与随包签名校验需要 node）"
fi

[[ -x "$JAVA_HOME/bin/java" ]] || fail "找不到 JDK：$JAVA_HOME/bin/java"
[[ -x "$GRADLE_BIN" ]] || fail "找不到 Gradle：$GRADLE_BIN"
[[ -d "$ANDROID_HOME/platforms/android-36" ]] || fail "找不到 android-36 SDK：$ANDROID_HOME"
[[ -d "$ANDROID_HOME/build-tools/35.0.0" ]] || fail "找不到 build-tools/35.0.0：$ANDROID_HOME"

# XZ for Java 1.10 (public domain) is a pinned local jar used by AblPatcher to
# LZMA-compress the rebuilt ABL firmware volume.  It is committed under
# app/libs/ so the offline build is reproducible; fail early with the download
# URL when it is missing or replaced.
XZ_JAR="$SCRIPT_DIR/app/libs/xz-1.10.jar"
XZ_JAR_URL="https://repo1.maven.org/maven2/org/tukaani/xz/1.10/xz-1.10.jar"
XZ_JAR_SHA="95c63c1a55b22dd6453890a419cc1a640f790bbf7d8ae82db1e30aefefb08888"
[[ -f "$XZ_JAR" ]] || fail "缺少 xz for Java 1.10：$XZ_JAR（下载：curl -fL -o \"$XZ_JAR\" $XZ_JAR_URL）"
if command -v shasum >/dev/null 2>&1; then
  XZ_JAR_ACTUAL="$(shasum -a 256 "$XZ_JAR" | awk '{print $1}')"
else
  XZ_JAR_ACTUAL="$(sha256sum "$XZ_JAR" | awk '{print $1}')"
fi
[[ "$XZ_JAR_ACTUAL" == "$XZ_JAR_SHA" ]] \
  || fail "xz-1.10.jar SHA-256 不一致：$XZ_JAR_ACTUAL（预期 $XZ_JAR_SHA）"
echo "xz for Java 1.10: $XZ_JAR"
echo "  jar sha256     : $XZ_JAR_SHA"

echo "== Action 5 Workbench · Android build =="
echo "JAVA_HOME        : $JAVA_HOME"
echo "ANDROID_HOME     : $ANDROID_HOME"
echo "GRADLE           : $GRADLE_BIN"
echo "GRADLE_USER_HOME : ${GRADLE_USER_HOME:-<default>}"
echo "offline          : $OFFLINE"

# 1. Rebuild the shared frontend first (same rule as the macOS build): never
#    package a stale dist/web-dist that no longer matches workbench/web.
if [[ -n "${A5_WEB_DIST:-}" ]]; then
  WEB_DIST="$A5_WEB_DIST"
  [[ -f "$WEB_DIST/index.html" ]] || fail "A5_WEB_DIST 缺少 index.html：$WEB_DIST"
  echo "web 前端来源    : A5_WEB_DIST=$WEB_DIST（跳过重建）"
else
  WEB_DIST="$ROOT_DIR/dist/web-dist"
  echo "重新生成共享前端: $WEB_DIST"
  node "$ROOT_DIR/workbench/build-web-dist.mjs" "$WEB_DIST" \
    || fail "重建 dist/web-dist 失败"
fi
WEB_SOURCE="$WEB_DIST"
WEB_ORIGIN="dist/web-dist"
if [[ ! -f "$WEB_SOURCE/index.html" ]]; then
  fail "找不到共享前端：$WEB_SOURCE"
fi
ASSET_WEB="$SCRIPT_DIR/app/src/main/assets/web"
rm -rf "$ASSET_WEB"
mkdir -p "$ASSET_WEB"
for name in index.html app.js i18n.js style.css; do
  [[ -f "$WEB_SOURCE/$name" ]] || fail "共享前端缺少 ${name}：${WEB_SOURCE}"
  cp "$WEB_SOURCE/$name" "$ASSET_WEB/$name"
done
if [[ -f "$WEB_SOURCE/manifest.json" ]]; then
  cp "$WEB_SOURCE/manifest.json" "$ASSET_WEB/manifest.json"
fi
echo "web 前端来源    : $WEB_ORIGIN"
if command -v shasum >/dev/null 2>&1; then
  shasum -a 256 "$ASSET_WEB/index.html" "$ASSET_WEB/app.js" "$ASSET_WEB/i18n.js" "$ASSET_WEB/style.css" | sed 's/^/  asset sha256  /'
fi

# 1b. Copy the Qualcomm-signed Firehose programmer into APK assets for the
#     CP3 read-only EDL PoC.
#
#     This loader is a locally held Qualcomm signed programmer and MUST NOT be
#     redistributed in a public build.  The asset is gitignored; CP6 has to
#     replace it with a user-supplied/imported loader.
LOADER_ASSET_DIR="$SCRIPT_DIR/app/src/main/assets/edl"
LOADER_ASSET="$LOADER_ASSET_DIR/RedMagicCommon_8Gen2_devprg"
LOADER_DEFAULT="/Users/raven/Library/Application Support/Action5 Workbench/Images/RedMagicCommon_8Gen2_devprg"
LOADER_SOURCE="${A5_EDL_LOADER:-$LOADER_DEFAULT}"
rm -rf "$LOADER_ASSET_DIR"
mkdir -p "$LOADER_ASSET_DIR"
LOADER_PRESENT=0
if [[ -f "$LOADER_SOURCE" ]]; then
  cp "$LOADER_SOURCE" "$LOADER_ASSET"
  LOADER_PRESENT=1
  LOADER_BYTES="$(wc -c < "$LOADER_ASSET" | tr -d ' ')"
  echo "EDL loader 来源  : $LOADER_SOURCE"
  echo "EDL loader 大小  : $LOADER_BYTES bytes"
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$LOADER_ASSET" | sed 's/^/  loader sha256  /'
  fi
else
  echo "警告：找不到 EDL loader（${LOADER_SOURCE}）。" >&2
  echo "警告：APK 将不包含 Firehose loader；/api/edl/read 会返回可读的“loader 缺失”错误。" >&2
  echo "警告：可用 A5_EDL_LOADER=/path/to/RedMagicCommon_8Gen2_devprg 指定本地文件。" >&2
fi

# 1c. No candidate ABL is packaged any more: CP4 derives it on the device from
#     the stock `abl_a`/`abl_b` read-back through AblPatcher (XZ for Java).  The
#     only build input an offline JVM test needs is the stock partition itself.
#     The proprietary stock ABL is gitignored and copied to the test-fixtures
#     directory only; it is never packaged into the APK.
STOCK_FIXTURE_DEFAULT="$ROOT_DIR/dist/android/cp3-edl-read-20261201-172430/abl_a.bin"
STOCK_FIXTURE_SOURCE="${A5_STOCK_ABL_FIXTURE:-$STOCK_FIXTURE_DEFAULT}"
STOCK_FIXTURE_SHA="c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469"
STOCK_FIXTURE_DST="$SCRIPT_DIR/app/build/test-fixtures/abl-stock.bin"
mkdir -p "$(dirname "$STOCK_FIXTURE_DST")"
if [[ -f "$STOCK_FIXTURE_SOURCE" ]]; then
  cp "$STOCK_FIXTURE_SOURCE" "$STOCK_FIXTURE_DST"
  if command -v shasum >/dev/null 2>&1; then
    STOCK_FIXTURE_ACTUAL="$(shasum -a 256 "$STOCK_FIXTURE_DST" | awk '{print $1}')"
  else
    STOCK_FIXTURE_ACTUAL="$(sha256sum "$STOCK_FIXTURE_DST" | awk '{print $1}')"
  fi
  echo "stock ABL fixture: $STOCK_FIXTURE_SOURCE"
  echo "  fixture sha256 : $STOCK_FIXTURE_ACTUAL"
  [[ "$STOCK_FIXTURE_ACTUAL" == "$STOCK_FIXTURE_SHA" ]] \
    || fail "stock ABL fixture SHA-256 不是已验证的 stock 基线：$STOCK_FIXTURE_ACTUAL"
else
  rm -f "$STOCK_FIXTURE_DST"
  echo "警告：找不到 stock ABL fixture（${STOCK_FIXTURE_SOURCE}）。" >&2
  echo "警告：AblPatcherTest 将跳过（JUnit assumption）；APK 构建不受影响。" >&2
  echo "警告：可用 A5_STOCK_ABL_FIXTURE=/path/to/abl_a.bin（1 MiB stock read-back）指定。" >&2
fi

# 1d. In-APK notice for the one remaining local, non-redistributable material.
#
#     The pre-built candidate ABL asset is gone: /api/edl/write derives the
#     candidate from this device's own stock abl_a/abl_b backup at write time
#     (AblPatcher).  Only the Qualcomm-signed loader is still packaged, by the
#     user's explicit local-packaging authorization; it must never be
#     redistributed in a public build.
NOTICE_ASSET="$LOADER_ASSET_DIR/NOTICE-cp4.txt"
cat > "$NOTICE_ASSET" <<'NOTICE'
Action 5 Workbench CP4 material notice - NOT for redistribution
===============================================================
assets/edl/RedMagicCommon_8Gen2_devprg
  Qualcomm/device-vendor signed Firehose programmer. Local research PoC only,
  packaged locally with the user's explicit authorization; must not be
  redistributed or included in any public release build.

Candidate engineering ABL: NOT PACKAGED
  The APK no longer contains self-built-abl-2026-11-30.img or any other
  pre-built ABL.  /api/edl/write derives the candidate ABL on the phone at
  write time from the camera's own stock abl_a/abl_b read-back (AblPatcher,
  XZ for Java LZMA), and fails closed with abl_stock_mismatch when neither slot
  is the pinned stock baseline.  Nothing derived is redistributed either; the
  derivation is temporary local PoC material for this one device.

CP6 must replace the loader with an explicit user-supplied/imported file.
NOTICE
echo "APK 材料声明     : assets/edl/NOTICE-cp4.txt"

# 1e. Package the camera-side support payload for CP5B package lifecycle.
#
#     These files are this project's own source (`foundation/host`,
#     `foundation/runtime`, `workbench/runtime`); they are pushed to the camera
#     at apply time and executed by systemd-run.  The APK never executes them on
#     the phone.  The in-APK notice records that the CP3/CP4 EDL materials
#     remain local-only PoC material and that support-file licensing ships
#     with CP6.
A5_HOST_DIR="$SCRIPT_DIR/app/src/main/assets/a5-host"
rm -rf "$A5_HOST_DIR"
mkdir -p "$A5_HOST_DIR"
SUPPORT_FILES=(
  camera_lifecycle.py file_transaction.py lifecycle.py packages.py
  device_services.py workbench_device.py warm_reload.py
)
for name in "${SUPPORT_FILES[@]}"; do
  source_file="$ROOT_DIR/foundation/host/$name"
  [[ -f "$source_file" ]] || fail "缺少相机侧支持文件：$source_file"
  cp "$source_file" "$A5_HOST_DIR/$name"
done
cp "$ROOT_DIR/foundation/runtime/profile.json" "$A5_HOST_DIR/target-profile.json"
cp "$ROOT_DIR/workbench/runtime/warm_launch.py" "$A5_HOST_DIR/warm_launch.py"
cp "$ROOT_DIR/workbench/runtime/liba5_warm_reload.so" "$A5_HOST_DIR/liba5_warm_reload.so"
[[ -f "$ROOT_DIR/workbench/release-public.pem" ]] || fail "缺少 Ed25519 发布公钥 workbench/release-public.pem"
cp "$ROOT_DIR/workbench/release-public.pem" "$A5_HOST_DIR/release-public.pem"
[[ -f "$ROOT_DIR/workbench/capability-release-public.pem" ]] || fail "缺少 capability 发布公钥 workbench/capability-release-public.pem"
cp "$ROOT_DIR/workbench/capability-release-public.pem" "$A5_HOST_DIR/capability-release-public.pem"
cat > "$A5_HOST_DIR/NOTICE-cp5b.txt" <<'NOTICE'
Action 5 Workbench CP5B camera-side support payload - NOTICE
============================================================
This APK contains the following local research/build payloads:

assets/a5-host/*.py, warm_launch.py, liba5_warm_reload.so,
target-profile.json
  Camera-side support files from this project (foundation/host and
  workbench/runtime).  They are pushed to the rooted camera at apply time and
  run there by systemd-run.  The project license/notice for these files ships
  with CP6.

assets/a5-host/release-public.pem
assets/a5-host/capability-release-public.pem
  Ed25519 public key used to verify imported capability archives.  Public key
  only; the private signing key is never in the APK.

assets/edl/RedMagicCommon_8Gen2_devprg
  Local CP3 PoC material only; MUST NOT be redistributed or included in a
  public release build (see assets/edl/NOTICE-cp4.txt).  The candidate ABL is
  no longer packaged; it is derived on-device from the stock partition.
  CP6 replaces the loader with an explicit user-supplied import.

assets/a5-packages/**
  Capability archives from this project's local-review channel, copied from
  dist/workbench-acceptance when available.  Redistribution of these archives
  is not granted by this APK; CP6 must define the distribution policy.
NOTICE
echo "CP5B 支持资产   : assets/a5-host（${#SUPPORT_FILES[@]} 个 Python 文件 + profile/runtime/公钥/NOTICE）"

# 1f. Package the capability catalog for /api/import-bundled and default
#     foundation/a5CLI plans.  Source: dist/workbench-acceptance (local build).
#     When it is absent the APK still builds; /api/import works, but
#     /api/import-bundled returns a readable "not_bundled" error and no default
#     package is available for planning.
A5_PACKAGE_DIR="$SCRIPT_DIR/app/src/main/assets/a5-packages"
BUNDLES="$ROOT_DIR/dist/workbench-acceptance"
rm -rf "$A5_PACKAGE_DIR"
mkdir -p "$A5_PACKAGE_DIR/optional"
PACKAGE_PROFILE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["id"])' "$ROOT_DIR/foundation/runtime/profile.json")"
if [[ -f "$BUNDLES/build.json" ]]; then
  python3 - "$BUNDLES" "$A5_PACKAGE_DIR" "$PACKAGE_PROFILE" <<'PY'
import json, os, shutil, sys
bundles, target, profile = sys.argv[1], sys.argv[2], sys.argv[3]
build = json.load(open(os.path.join(bundles, "build.json")))
artifacts = build.get("artifacts", {})
optional_prefixes = ("a5-photo-enhance-", "a5-devtools-ui-")
# AAPT2 auto-decompresses assets whose name ends in ".gz" (dropping the
# suffix), which would corrupt the archive.  Store the same bytes under
# ".a5pkg" so the APK asset keeps the exact sha256 from build.json.
def asset_name(name):
    if name.endswith(".tar.gz"):
        return name[:-7] + ".a5pkg"
    return name
copy = {}
for name, digest in artifacts.items():
    if name.startswith("a5-foundation-") or name.startswith("a5CLI-"):
        source = os.path.join(bundles, name)
        if os.path.isfile(source):
            shutil.copyfile(source, os.path.join(target, asset_name(name)))
            copy[asset_name(name)] = digest
for name, digest in artifacts.items():
    if name.startswith(optional_prefixes):
        source = os.path.join(bundles, "optional", name)
        signature = source + ".sig"
        if os.path.isfile(source) and os.path.isfile(signature):
            copy_name = asset_name(name)
            shutil.copyfile(source, os.path.join(target, "optional", copy_name))
            shutil.copyfile(signature, os.path.join(target, "optional", copy_name + ".sig"))
            copy[copy_name] = digest
build["artifacts"] = copy
build["profile"] = profile
json.dump(build, open(os.path.join(target, "build.json"), "w"), sort_keys=True)
print("默认包 %d，可选包 %d" % (
    len([n for n in copy if not n.startswith(optional_prefixes)]),
    len([n for n in copy if n.startswith(optional_prefixes)])))
PY
  echo "包清单来源       : $BUNDLES"
  python3 - "$A5_PACKAGE_DIR/build.json" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1]))
for name in sorted(doc["artifacts"]):
    print("  catalog %s %s" % (doc["artifacts"][name], name))
PY
else
  python3 - "$A5_PACKAGE_DIR" "$PACKAGE_PROFILE" <<'PY'
import json, sys
json.dump({"protocol": 2, "profile": sys.argv[2], "channel": "local-review", "artifacts": {}},
          open(sys.argv[1] + "/build.json", "w"), sort_keys=True)
PY
  echo "警告：找不到 $BUNDLES/build.json；APK 不包含默认/可选能力包。" >&2
  echo "警告：/api/import 仍可用；/api/import-bundled 将返回可读的 not_bundled 错误。" >&2
fi

# Optional packages are not part of build.json's default artifacts.  Copy them
# independently so the APK build and the bundled-import test keep working.
if [[ -d "$BUNDLES/optional" ]]; then
  for source in "$BUNDLES/optional/"*.tar.gz; do
    [[ -f "$source" ]] || continue
    [[ -f "$source.sig" ]] || continue
    name="$(basename "$source" .tar.gz)"
    cp "$source" "$A5_PACKAGE_DIR/optional/$name.a5pkg"
    cp "$source.sig" "$A5_PACKAGE_DIR/optional/$name.a5pkg.sig"
  done
fi
# Register copied optional packages in the generated build.json so
# PackageCatalog.bundledOptional() can find their digests and signatures.
if [[ -d "$A5_PACKAGE_DIR/optional" ]]; then
  python3 - "$A5_PACKAGE_DIR" <<'PY'
import hashlib, json, os, sys
root = sys.argv[1]
path = os.path.join(root, "build.json")
doc = json.load(open(path))
artifacts = doc.setdefault("artifacts", {})
for name in sorted(os.listdir(os.path.join(root, "optional"))):
    if not name.endswith(".a5pkg"):
        continue
    full = os.path.join(root, "optional", name)
    artifacts[name] = hashlib.sha256(open(full, "rb").read()).hexdigest()
with open(path, "w") as out:
    json.dump(doc, out, sort_keys=True)
PY
fi

# 1g. Release-integrity gate (Node Ed25519; no OpenSSL dependency):
#     - dist build.json + every default package must be signed by release key
#     - every optional package must be signed by release or capability key
#     - generated assets build.json protocol/SHA-256 and optional .sig must pass
#     The gate fails when the optional set is empty (a release APK without the
#     optional packages is not publishable) and never silently skips.
A5_HOST_DIR="$SCRIPT_DIR/app/src/main/assets/a5-host"
echo "== 随包能力包/签名校验（node Ed25519）=="
node "$ROOT_DIR/tools/verify-bundled-packages.mjs" \
  --bundles "$BUNDLES" \
  --assets "$A5_PACKAGE_DIR" \
  --release-key "$ROOT_DIR/workbench/release-public.pem" \
  --capability-key "$ROOT_DIR/workbench/capability-release-public.pem" \
  || fail "随包能力包/签名校验失败"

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
  TEST_RESULTS="$SCRIPT_DIR/app/build/test-results/testDebugUnitTest"
  if compgen -G "$TEST_RESULTS/TEST-*.xml" > /dev/null; then
    TEST_TOTAL="$(grep -h -o 'tests="[0-9]*"' "$TEST_RESULTS"/TEST-*.xml | sed 's/[^0-9]//g' | paste -sd+ - | bc)"
    TEST_FAILURES="$(grep -h -o 'failures="[0-9]*"' "$TEST_RESULTS"/TEST-*.xml | sed 's/[^0-9]//g' | paste -sd+ - | bc)"
    TEST_ERRORS="$(grep -h -o 'errors="[0-9]*"' "$TEST_RESULTS"/TEST-*.xml | sed 's/[^0-9]//g' | paste -sd+ - | bc)"
    echo "JVM 测试：${TEST_TOTAL} 个（failures=${TEST_FAILURES} errors=${TEST_ERRORS}）"
  fi
fi

# 4. Build the APK. A5_ANDROID_SIGN=hybrid builds a non-debuggable release APK
#    signed with Android 17+ APK Signature Scheme v3.2 (EC P-384 + ML-DSA-65).
#    The default remains the local debug APK for tests and non-release builds.
ANDROID_SIGN_MODE="${A5_ANDROID_SIGN:-debug}"
case "$ANDROID_SIGN_MODE" in
  debug)
    BUILD_TASK="assembleDebug"
    APK="$SCRIPT_DIR/app/build/outputs/apk/debug/app-debug.apk"
    ;;
  hybrid)
    BUILD_TASK="assembleRelease"
    APK="$SCRIPT_DIR/app/build/outputs/apk/release/app-release-unsigned.apk"
    ;;
  *)
    fail "A5_ANDROID_SIGN 只支持 debug 或 hybrid（当前：$ANDROID_SIGN_MODE）"
    ;;
esac
echo "== gradle $BUILD_TASK =="
if ! "$GRADLE_BIN" "${GRADLE_ARGS[@]}" "$BUILD_TASK" 2>&1 | tee -a "$LOG"; then
  echo "构建失败。若为依赖缺失，去掉 --offline 重试：A5_GRADLE_OFFLINE=0 $0" >&2
  echo "gradle 日志：$LOG" >&2
  exit 1
fi
[[ -f "$APK" ]] || fail "$BUILD_TASK 成功但找不到 APK：$APK"

# 5. Publish the versioned artifact.
mkdir -p "$ROOT_DIR/dist/android"
OUT="$ROOT_DIR/dist/android/Action5Workbench-${WORKBENCH_VERSION}-${RELEASE_DATE}-public.apk"
if [[ -f "$OUT" && "${A5_OVERWRITE:-0}" != "1" ]]; then
  fail "目标产物已存在：$OUT（如确需覆盖，设置 A5_OVERWRITE=1）"
fi
if [[ "$ANDROID_SIGN_MODE" == "hybrid" ]]; then
  SIGN_DIR="${A5_SIGNING_DIR:-$HOME/.config/action5-enhance/signing/android-release-v1}"
  SIGN_APKSIGNER="${A5_APKSIGNER:-$ANDROID_HOME/build-tools/37.0.0/apksigner}"
  SIGN_JAVA_HOME="${A5_SIGNING_JAVA_HOME:-$HOME/tools/jdk-25.0.5.1+2/Contents/Home}"
  LEGACY_KS="$SIGN_DIR/classical-keystore.p12"
  HYBRID_KS="$SIGN_DIR/hybrid-ec.p12"
  PQC_KS="$SIGN_DIR/pqc-keystore.p12"
  LEGACY_PASS_FILE="$SIGN_DIR/classical-keystore.pass"
  HYBRID_PASS_FILE="$SIGN_DIR/hybrid-keystore.pass"
  PQC_PASS_FILE="$SIGN_DIR/pqc-keystore.pass"
  LINEAGE_CLASSICAL="$SIGN_DIR/lineage-classical.bin"
  LINEAGE_PQC="$SIGN_DIR/lineage-pqc.bin"
  for required in "$SIGN_APKSIGNER" "$SIGN_JAVA_HOME/bin/java" "$LEGACY_KS" "$HYBRID_KS" "$PQC_KS" \
                  "$LEGACY_PASS_FILE" "$HYBRID_PASS_FILE" "$PQC_PASS_FILE" "$LINEAGE_CLASSICAL" "$LINEAGE_PQC"; do
    [[ -e "$required" ]] || fail "缺少 hybrid 签名材料：$required（先按 release/ANDROID_SIGNING.md 生成）"
  done
  LEGACY_PASS="$(cat "$LEGACY_PASS_FILE")"
  HYBRID_PASS="$(cat "$HYBRID_PASS_FILE")"
  PQC_PASS="$(cat "$PQC_PASS_FILE")"
  echo "== apksigner hybrid v3.2（EC P-384 + ML-DSA-65）=="
  JAVA_HOME="$SIGN_JAVA_HOME" "$SIGN_APKSIGNER" sign \
    --ks "$LEGACY_KS" --ks-key-alias action5-classical --ks-pass "pass:$LEGACY_PASS" \
    --next-signer \
      --ks "$HYBRID_KS" --ks-key-alias action5-hybrid-ec --ks-pass "pass:$HYBRID_PASS" \
      --signer-lineage "$LINEAGE_CLASSICAL" --hybrid-signer-role classical \
    --next-signer \
      --ks "$PQC_KS" --ks-key-alias action5-pqc --ks-pass "pass:$PQC_PASS" \
      --signer-lineage "$LINEAGE_PQC" --hybrid-signer-role pqc \
    --hybrid-min-sdk-version 37 \
    --out "$OUT" "$APK"
  VERIFY_TXT="$ROOT_DIR/dist/android/verify-${WORKBENCH_VERSION}-${RELEASE_DATE}.txt"
  JAVA_HOME="$SIGN_JAVA_HOME" "$SIGN_APKSIGNER" verify --verbose --print-certs "$OUT" | tee "$VERIFY_TXT"
  grep -q "Verified using v3.2 scheme (APK Signature Scheme v3.2): true" "$VERIFY_TXT" \
    || fail "APK 未包含 v3.2 hybrid 签名"
  grep -q "V3.2 Hybrid PQC Signer" "$VERIFY_TXT" \
    || fail "APK 缺少 v3.2 Hybrid PQC Signer"
else
  cp "$APK" "$OUT"
fi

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
GRADLE_VERSION_NAME="$(grep -oE 'versionName = "[^"]+"' "$SCRIPT_DIR/app/build.gradle.kts" | head -1 | sed 's/.*= "//; s/"$//')"
GRADLE_VERSION_CODE="$(grep -oE 'versionCode = [0-9]+' "$SCRIPT_DIR/app/build.gradle.kts" | head -1 | grep -oE '[0-9]+')"
[[ "$GRADLE_VERSION_NAME" == "$WORKBENCH_VERSION" ]] \
  || fail "build.gradle versionName（${GRADLE_VERSION_NAME}）与 A5_VERSION（${WORKBENCH_VERSION}）不一致"
grep -q "versionName='$WORKBENCH_VERSION'" <<<"$BADGING" \
  || fail "APK versionName 与 A5_VERSION（${WORKBENCH_VERSION}）不一致"
grep -q "versionCode='$GRADLE_VERSION_CODE'" <<<"$BADGING" \
  || fail "APK versionCode（${GRADLE_VERSION_CODE}）与 build.gradle 不一致"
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

LOADER_LISTING="$(unzip -l "$OUT" | grep -E 'assets/edl/RedMagicCommon_8Gen2_devprg' || true)"
echo
echo "== EDL loader 检查 =="
if [[ -n "$LOADER_LISTING" ]]; then
  printf '%s\n' "$LOADER_LISTING"
  if command -v shasum >/dev/null 2>&1; then
    unzip -p "$OUT" assets/edl/RedMagicCommon_8Gen2_devprg \
      | shasum -a 256 | sed 's/^/  APK 内 loader sha256  /'
  fi
  echo "APK 内含 Firehose loader：是（仅限本地 CP3 PoC，不可随公开发行包分发）"
else
  echo "APK 内含 Firehose loader：否（构建警告，未失败；/api/edl/read 会返回 loader 缺失错误）"
  if [[ "$LOADER_PRESENT" == "1" ]]; then
    echo "警告：loader 已复制到 assets 但未出现在 APK 中，请检查打包流程。" >&2
  fi
fi

ABL_LISTING="$(unzip -l "$OUT" | grep -E 'assets/edl/.*(self-built-abl|\.img)' || true)"
echo
echo "== 候选 ABL 资产检查（应不存在） =="
if [[ -n "$ABL_LISTING" ]]; then
  printf '%s\n' "$ABL_LISTING"
  fail "APK 仍包含候选 ABL 资产；CP4 自取改造不允许打包预生成 ABL（应由 AblPatcher 在写入时派生）"
else
  echo "APK 内候选 ABL 资产：无（写入时从设备 stock 备份派生）"
fi

NOTICE_LISTING="$(unzip -l "$OUT" | grep -E 'assets/edl/NOTICE-cp4.txt' || true)"
echo
echo "== APK 内材料声明检查 =="
if [[ -n "$NOTICE_LISTING" ]]; then
  printf '%s\n' "$NOTICE_LISTING"
  unzip -p "$OUT" assets/edl/NOTICE-cp4.txt | grep -q "NOT for redistribution" \
    || fail "APK 内材料声明内容异常"
  echo "APK 内含材料声明：是（assets/edl/NOTICE-cp4.txt，声明仅限本地 PoC、不可分发）"
else
  fail "APK 内缺少 assets/edl/NOTICE-cp4.txt 材料声明"
fi

DEX_ADB="$(unzip -p "$OUT" 'classes*.dex' 2>/dev/null \
  | LC_ALL=C tr -c '[:print:]' '\n' \
  | grep -oE 'Ldev/action5/workbench/(AdbClient|AdbRootVerification|AndroidAdbRunner|RsaAdbAuth|AdbPacketCodec);' \
  | sort -u || true)"
echo
echo "== CP5 ADB 类检查 =="
if [[ -n "$DEX_ADB" ]]; then
  printf '%s\n' "$DEX_ADB"
  echo "APK 内含原生 ADB client / Root 验收类：是"
else
  fail "APK dex 中缺少 CP5 ADB client 类（AdbClient/AdbRootVerification/AndroidAdbRunner）"
fi

A5_HOST_CHECK="$(unzip -l "$OUT" | grep -E 'assets/a5-host/(workbench_device.py|target-profile.json|warm_launch.py|liba5_warm_reload.so|release-public.pem|capability-release-public.pem|NOTICE-cp5b.txt)' | wc -l | tr -d ' ')"
echo
echo "== CP5B 相机侧支持资产检查 =="
if [[ "$A5_HOST_CHECK" == "7" ]]; then
  unzip -l "$OUT" | grep -E 'assets/a5-host/' | sed 's/^/  /'
  echo "APK 内含 CP5B 相机侧支持文件：是"
else
  fail "APK 内 CP5B 支持资产不完整（找到 $A5_HOST_CHECK/7 个关键文件）"
fi
if unzip -p "$OUT" assets/a5-host/NOTICE-cp5b.txt | grep -q "NOT for redistribution\|MUST NOT be redistributed"; then
  echo "APK 内含 CP5B 材料声明：是"
else
  fail "APK 内 CP5B NOTICE 内容异常"
fi

echo
echo "== 能力包清单检查 =="
PACKAGE_ASSETS="$(unzip -l "$OUT" | grep -E 'assets/a5-packages/(build.json|[^/]+\.tar\.gz|optional/)' || true)"
if [[ -n "$PACKAGE_ASSETS" ]]; then
  printf '%s\n' "$PACKAGE_ASSETS"
  unzip -p "$OUT" assets/a5-packages/build.json | grep -q '"artifacts"' \
    || fail "APK 内 assets/a5-packages/build.json 内容异常"
  echo "APK 内能力包清单：是"
else
  echo "警告：APK 内没有能力包清单资产（构建时可缺少 dist/workbench-acceptance）。" >&2
fi

DEX_CP5B="$(unzip -p "$OUT" 'classes*.dex' 2>/dev/null \
  | LC_ALL=C tr -c '[:print:]' '\n' \
  | grep -oE 'Ldev/action5/workbench/(AdbSync|RemotePackageDevice|PackageService|PackageCatalog|ArchiveImporter|TarGzReader|PackagePlanner|AndroidPackageRuntime);' \
  | sort -u || true)"
echo
echo "== CP5B 包生命周期类检查 =="
if [[ -n "$DEX_CP5B" ]]; then
  printf '%s\n' "$DEX_CP5B"
  echo "APK 内含 CP5B sync/导入/计划/执行类：是"
else
  fail "APK dex 中缺少 CP5B 包生命周期类"
fi

DEX_ABL="$(unzip -p "$OUT" 'classes*.dex' 2>/dev/null \
  | LC_ALL=C tr -c '[:print:]' '\n' \
  | grep -oE 'Ldev/action5/workbench/AblPatcher;|Lorg/tukaani/xz/LZMA(OutputStream|InputStream);' \
  | sort -u || true)"
echo
echo "== ABL 自取派生类检查 =="
if [[ -n "$DEX_ABL" ]]; then
  printf '%s\n' "$DEX_ABL"
  echo "APK 内含 AblPatcher 与 XZ for Java LZMA 类：是"
else
  fail "APK dex 中缺少 AblPatcher / XZ LZMA 类"
fi

echo
echo "构建与校验完成。"
