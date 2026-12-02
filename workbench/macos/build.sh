#!/bin/bash
# Build the macOS Workbench app and DMG.
#
# One command produces:
#   dist/macos/Action5 Workbench.app
#   dist/macos/Action5-Workbench-<version>-macOS.dmg
#   dist/macos/SHA256SUMS
#   dist/macos/BUILD-INFO.txt
#   dist/macos/build-warnings.txt (only when something degraded)
#
# Requirements on the build host:
#   - macOS on arm64 (the bundled Node/Python runtimes are darwin-arm64)
#   - Command Line Tools (Xcode.app is not required; this machine has no
#     accepted Xcode license, so the script always uses the CLT toolchain)
#   - network access for the first run (Node/Python tarballs + PyPI), unless
#     the tarballs are provided through A5_NODE_TARBALL / A5_PYTHON_TARBALL
#
# Optional environment:
#   A5_VERSION            app version, e.g. 0.4.0 (default 0.4.0)
#   A5_RELEASE_DATE       release date used in the DMG name (default 2026-12-01)
#   A5_BUILD_NUMBER       CFBundleVersion (default 1)
#   A5_NODE_TARBALL       local node-vXX-darwin-arm64.tar.gz
#   A5_PYTHON_TARBALL     local python-build-standalone install_only.tar.gz
#   A5_ADB                adb binary to bundle (default /opt/homebrew/bin/adb)
#   A5_SIGN_IDENTITY      codesign identity (default "-" = ad-hoc)
#   A5_SKIP_DMG=1         build only the .app
#   A5_SKIP_PIP=1         skip pip dependency install (debug builds)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO"

VERSION="${A5_VERSION:-0.4.0}"
RELEASE_DATE="${A5_RELEASE_DATE:-2026-12-01}"
BUILD_NUMBER="${A5_BUILD_NUMBER:-1}"
NODE_VERSION="22.22.0"
PYTHON_VERSION="3.12.16"
PYTHON_RELEASE="20261124"
SIGN_IDENTITY="${A5_SIGN_IDENTITY:--}"
OUT="$REPO/dist/macos"
RUNTIME="$OUT/runtime"
APP="$OUT/Action5 Workbench.app"
APP_NAME="Action 5 Workbench"
DMG="$OUT/Action5-Workbench-${VERSION}-${RELEASE_DATE}-macOS.dmg"
WARNINGS="$OUT/build-warnings.txt"
INFO="$OUT/BUILD-INFO.txt"
CLT="/Library/Developer/CommandLineTools"
SWIFTC="/usr/bin/swiftc"
RES="$APP/Contents/Resources/Action5-Workbench"

mkdir -p "$OUT"
rm -f "$WARNINGS"
: > "$OUT/build.log"
trap 'code=$?; if [[ $code -ne 0 ]]; then printf "[%s] BUILD FAILED exit=%s\n" "$(date "+%H:%M:%S")" "$code" | tee -a "$OUT/build.log" >&2; fi' EXIT

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$OUT/build.log"; }
warn() {
  printf '[%s] WARNING: %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$OUT/build.log" >&2
  printf '%s\n' "$*" >> "$WARNINGS"
}
die() {
  printf '[%s] ERROR: %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$OUT/build.log" >&2
  exit 1
}
require() {
  command -v "$1" >/dev/null 2>&1 || die "缺少命令：$1"
}

require rsync
require shasum
require hdiutil
require codesign
require plutil
require tar
require gzip
require curl

[[ "$(uname -s)" == "Darwin" ]] || die "此构建脚本只能在 macOS 上运行。"
[[ "$(uname -m)" == "arm64" ]] || die "内置运行时是 darwin-arm64，请在 Apple Silicon 上构建。"
[[ -x "$SWIFTC" ]] || die "找不到 Command Line Tools 的 swiftc：$SWIFTC"

# ---------------------------------------------------------------- web-dist ---
build_web_dist() {
  log "构建共享前端 web-dist"
  local hasher="/opt/homebrew/bin/node"
  [[ -x "$hasher" ]] || hasher="$(command -v node || true)"
  [[ -n "$hasher" ]] || die "构建 web-dist 需要系统 node（/opt/homebrew/bin/node 或 PATH 中的 node）。"
  if [[ -f "$REPO/workbench/build-web-dist.mjs" ]]; then
    "$hasher" "$REPO/workbench/build-web-dist.mjs" "$OUT/web-dist" | tee -a "$OUT/build.log" || die "web-dist 构建失败"
    [[ -f "$OUT/web-dist/manifest.json" ]] || die "web-dist 缺少 manifest.json"
  else
    warn "workbench/build-web-dist.mjs 不存在，直接复制 workbench/web（不生成 manifest hash）"
    rm -rf "$OUT/web-dist"
    rsync -a --exclude '.DS_Store' "$REPO/workbench/web/" "$OUT/web-dist/"
  fi
  for name in index.html app.js style.css manifest.json; do
    [[ -f "$OUT/web-dist/$name" ]] || die "web-dist 缺少 $name"
  done
}

# ------------------------------------------------------------------- node ----
ensure_node() {
  log "准备内置 Node $NODE_VERSION"
  if [[ -x "$RUNTIME/node/bin/node" ]]; then
    local current
    current="$("$RUNTIME/node/bin/node" --version 2>/dev/null || true)"
    if [[ "$current" == "v$NODE_VERSION" ]]; then
      log "复用已有 Node：$current"
      return
    fi
  fi
  rm -rf "$RUNTIME/node"
  mkdir -p "$RUNTIME/node"
  local tarball=""
  if [[ -n "${A5_NODE_TARBALL:-}" ]]; then
    tarball="$A5_NODE_TARBALL"
  elif [[ -f /tmp/speed.node ]]; then
    tarball="/tmp/speed.node"
  else
    mkdir -p "$OUT/downloads"
    tarball="$OUT/downloads/node-v$NODE_VERSION-darwin-arm64.tar.gz"
    if [[ ! -s "$tarball" ]]; then
      log "下载 Node：https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-darwin-arm64.tar.gz"
      curl -fL --retry 2 --connect-timeout 20 -o "$tarball" \
        "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-darwin-arm64.tar.gz" \
        || die "Node 下载失败；可用 A5_NODE_TARBALL 指定本地 tarball"
    fi
  fi
  [[ -s "$tarball" ]] || die "Node tarball 不存在：$tarball"
  gzip -t "$tarball" || die "Node tarball 损坏：$tarball"
  tar -xzf "$tarball" -C "$RUNTIME/node" --strip-components=1
  [[ -x "$RUNTIME/node/bin/node" ]] || die "Node 解压后缺少 bin/node"
  local got
  got="$("$RUNTIME/node/bin/node" --version)"
  [[ "$got" == "v$NODE_VERSION" ]] || die "Node 版本不符：$got != v$NODE_VERSION"
  log "Node 就绪：$got"
}

# ----------------------------------------------------------------- python ----
ensure_python() {
  log "准备内置 Python $PYTHON_VERSION"
  if [[ -x "$RUNTIME/python/bin/python3" ]]; then
    local current
    current="$("$RUNTIME/python/bin/python3" --version 2>/dev/null || true)"
    if [[ "$current" == "Python $PYTHON_VERSION" ]]; then
      log "复用已有 Python：$current"
      install_python_deps
      return
    fi
  fi
  rm -rf "$RUNTIME/python"
  mkdir -p "$RUNTIME/python"
  local tarball=""
  if [[ -n "${A5_PYTHON_TARBALL:-}" ]]; then
    tarball="$A5_PYTHON_TARBALL"
  elif [[ -f /tmp/python-standalone.tar.gz ]]; then
    tarball="/tmp/python-standalone.tar.gz"
  else
    mkdir -p "$OUT/downloads"
    tarball="$OUT/downloads/cpython-$PYTHON_VERSION+$PYTHON_RELEASE-aarch64-apple-darwin-install_only.tar.gz"
    if [[ ! -s "$tarball" ]]; then
      log "下载 Python standalone：$PYTHON_RELEASE"
      curl -fL --retry 2 --connect-timeout 20 -o "$tarball" \
        "https://github.com/astral-sh/python-build-standalone/releases/download/$PYTHON_RELEASE/cpython-$PYTHON_VERSION+$PYTHON_RELEASE-aarch64-apple-darwin-install_only.tar.gz" \
        || die "Python 下载失败；可用 A5_PYTHON_TARBALL 指定本地 tarball"
    fi
  fi
  [[ -s "$tarball" ]] || die "Python tarball 不存在：$tarball"
  gzip -t "$tarball" || die "Python tarball 损坏：$tarball"
  tar -xzf "$tarball" -C "$RUNTIME/python" --strip-components=1
  [[ -x "$RUNTIME/python/bin/python3" ]] || die "Python 解压后缺少 bin/python3"
  local got
  got="$("$RUNTIME/python/bin/python3" --version)"
  [[ "$got" == "Python $PYTHON_VERSION" ]] || die "Python 版本不符：$got != Python $PYTHON_VERSION"
  log "Python 就绪：$got"
  install_python_deps
}

install_python_deps() {
  [[ "${A5_SKIP_PIP:-0}" == "1" ]] && { log "A5_SKIP_PIP=1，跳过 Python 依赖安装"; return; }
  local python="$RUNTIME/python/bin/python3"
  local record="$RUNTIME/python/.a5-pip-state.txt"
  # pyusb is needed by the EDL/libusb path.  edlclient is not published on PyPI
  # under that name; keep trying PyPI but never fail the build for it.
  if "$python" -m pip install --disable-pip-version-check --no-input --upgrade pip pyusb \
      >>"$OUT/build.log" 2>&1; then
    log "pip：pyusb 安装成功"
  else
    warn "pip 安装 pyusb 失败；真实相机 EDL/pyusb 路径会提示缺依赖"
  fi
  # edlclient is not published on PyPI under that name.  A reviewed source
  # archive is vendored in third_party/python and extracted into the runtime so
  # a fresh DMG can do real EDL without the user installing an external Python.
  local edl_vendor="$REPO/third_party/python/edlclient-3.62-colorama-0.4.6.tar.gz"
  local site_packages="$RUNTIME/python/lib/python3.12/site-packages"
  if [[ -f "$edl_vendor" ]]; then
    tar -xzf "$edl_vendor" -C "$site_packages" || die "edlclient 内置包解压失败"
    mkdir -p "$RUNTIME/licenses"
    cp "$REPO/third_party/python/EDLCLIENT-LICENSE-GPL-3.0.txt" "$RUNTIME/licenses/edlclient-GPL-3.0.txt"
    cp "$REPO/third_party/python/COLORAMA-LICENSE-BSD-3-Clause.txt" "$RUNTIME/licenses/colorama-BSD-3-Clause.txt"
    log "edlclient：内置源码包已解压到 runtime"
  else
    warn "缺少 third_party/python/edlclient-3.62-colorama-0.4.6.tar.gz；真实 EDL 可能不可用"
  fi
  if ! "$python" -c 'from edlclient.Library.Connection.usblib import usb_class; from edlclient.Library.sahara import sahara; import colorama' \
      >>"$OUT/build.log" 2>&1; then
    warn "内置 edlclient 导入失败；真实 EDL 可能不可用（fixture 不受影响）"
  else
    log "edlclient：导入检查通过"
  fi
  {
    echo "python=$("$python" --version 2>&1)"
    echo "pip=$("$python" -m pip --version 2>&1 | head -1)"
    "$python" -c 'import usb; print("pyusb=" + usb.__version__)' 2>/dev/null || echo "pyusb=missing"
    "$python" -c 'import edlclient; print("edlclient=" + getattr(edlclient, "__version__", "present"))' 2>/dev/null || echo "edlclient=missing"
  } > "$record" 2>&1 || true
  cat "$record" >> "$OUT/build.log"
}

# ------------------------------------------------------------ adb / libusb ---
ensure_platform_tools() {
  log "准备内置 adb / fastboot"
  mkdir -p "$RUNTIME/platform-tools"
  local adb_source="${A5_ADB:-/opt/homebrew/bin/adb}"
  [[ -f "$adb_source" ]] || adb_source="$(command -v adb || true)"
  [[ -n "$adb_source" && -e "$adb_source" ]] || die "找不到 adb；用 A5_ADB 指定"
  cp -L "$adb_source" "$RUNTIME/platform-tools/adb"
  chmod +x "$RUNTIME/platform-tools/adb"
  local fastboot_source=""
  if [[ -f /opt/homebrew/bin/fastboot ]]; then
    fastboot_source=/opt/homebrew/bin/fastboot
  elif command -v fastboot >/dev/null 2>&1; then
    fastboot_source="$(command -v fastboot)"
  fi
  if [[ -n "$fastboot_source" ]]; then
    cp -L "$fastboot_source" "$RUNTIME/platform-tools/fastboot"
    chmod +x "$RUNTIME/platform-tools/fastboot"
  else
    warn "未找到 fastboot，包内只带 adb"
  fi
  local adb_version
  adb_version="$("$RUNTIME/platform-tools/adb" version 2>/dev/null | head -2 | tr '\n' ' ')"
  log "adb：$adb_version"

  log "准备内置 libusb（pyusb 后端，best effort）"
  mkdir -p "$RUNTIME/lib" "$RUNTIME/licenses"
  local libusb_source=""
  if [[ -e /opt/homebrew/lib/libusb-1.0.dylib ]]; then
    libusb_source=/opt/homebrew/lib/libusb-1.0.dylib
  fi
  if [[ -n "$libusb_source" ]]; then
    rm -f "$RUNTIME/lib/libusb-1.0.0.dylib" "$RUNTIME/lib/libusb-1.0.dylib"
    cp -L "$libusb_source" "$RUNTIME/lib/libusb-1.0.0.dylib"
    chmod 644 "$RUNTIME/lib/libusb-1.0.0.dylib"
    ln -sf libusb-1.0.0.dylib "$RUNTIME/lib/libusb-1.0.dylib"
    local copying
    copying="$(ls /opt/homebrew/Cellar/libusb/*/COPYING 2>/dev/null | head -1 || true)"
    if [[ -n "$copying" ]]; then
      cp "$copying" "$RUNTIME/licenses/libusb-COPYING.txt"
    else
      warn "未找到 libusb 许可证文本，DMG 中 libusb 的 LGPL 许可信息不完整"
    fi
    DYLD_FALLBACK_LIBRARY_PATH="$RUNTIME/lib" "$RUNTIME/python/bin/python3" -c \
      'import ctypes.util; print("libusb:", ctypes.util.find_library("usb-1.0"))' \
      | tee -a "$OUT/build.log"
    {
      echo "python=$("$RUNTIME/python/bin/python3" --version 2>&1)"
      echo "pip=$("$RUNTIME/python/bin/python3" -m pip --version 2>&1 | head -1)"
      echo "pyusb=$(DYLD_FALLBACK_LIBRARY_PATH="$RUNTIME/lib" "$RUNTIME/python/bin/python3" -c 'import usb; import usb.backend.libusb1 as b; print(usb.__version__, "libusb-backend" if b.get_backend() is not None else "no-libusb-backend")' 2>&1)"
      "$RUNTIME/python/bin/python3" -c 'import edlclient; print("edlclient=present")' 2>/dev/null || echo "edlclient=missing"
      echo "libusb=$(DYLD_FALLBACK_LIBRARY_PATH="$RUNTIME/lib" "$RUNTIME/python/bin/python3" -c 'import ctypes.util; print(ctypes.util.find_library("usb-1.0"))' 2>&1)"
    } > "$OUT/python-deps.txt"
    cat "$OUT/python-deps.txt" >> "$OUT/build.log"
  else
    warn "未找到 /opt/homebrew/lib/libusb-1.0.dylib；pyusb 在目标机器上可能缺少 libusb 后端"
  fi
}

# ------------------------------------------------------------------- app -----
build_app() {
  log "编译 Swift App 壳"
  rm -rf "$APP"
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
  # shellcheck disable=SC2086
  DEVELOPER_DIR="$CLT" "$SWIFTC" -O -whole-module-optimization \
    -target arm64-apple-macos13.0 \
    -framework AppKit -framework WebKit \
    -o "$APP/Contents/MacOS/Action5Workbench" \
    "$REPO"/workbench/macos/Sources/*.swift
  [[ -x "$APP/Contents/MacOS/Action5Workbench" ]] || die "Swift 编译失败"
  sed -e "s/__A5_VERSION__/$VERSION/g" -e "s/__A5_BUILD__/$BUILD_NUMBER/g" \
    "$REPO/workbench/macos/Info.plist" > "$APP/Contents/Info.plist"
  cp "$REPO/branding/action5-workbench.icns" "$APP/Contents/Resources/AppIcon.icns"
  plutil -lint "$APP/Contents/Info.plist" >/dev/null || die "Info.plist 不合法"
}

assemble_resources() {
  log "收集 App 资源"
  mkdir -p "$RES/dist"
  rsync -a --delete \
    --exclude 'macos' --exclude 'android' --exclude '__pycache__' --exclude '.DS_Store' --exclude '*.pyc' \
    --exclude '.git' "$REPO/workbench/" "$RES/workbench/"
  rsync -a --delete --exclude '__pycache__' --exclude '.DS_Store' --exclude '*.pyc' \
    "$REPO/foundation/" "$RES/foundation/"
  rsync -a --delete --exclude '__pycache__' --exclude '.DS_Store' --exclude '*.pyc' \
    "$REPO/tools/" "$RES/tools/"
  rsync -a --delete --exclude '.DS_Store' \
    "$REPO/dist/workbench-acceptance/" "$RES/dist/workbench-acceptance/"
  rsync -a --delete --exclude '.DS_Store' "$OUT/web-dist/" "$RES/dist/web-dist/"
  cp "$REPO/workbench/contract.json" "$RES/contract.json"
  rsync -a --delete "$RUNTIME/" "$RES/runtime/"
  chmod +x "$RES/runtime/platform-tools/adb" 2>/dev/null || true
  for required in \
    "workbench/local-server.mjs" "contract.json" "dist/web-dist/index.html" \
    "dist/web-dist/manifest.json" "dist/workbench-acceptance/build.json" \
    "dist/workbench-acceptance/build.json.sig" \
    "dist/workbench-acceptance/a5-foundation-0.4.2-ac204-b4deabe-5.15.123-ab602.tar.gz.sig" \
    "dist/workbench-acceptance/a5CLI-0.4.0-ac204-b4deabe-5.15.123-ab602.tar.gz.sig" \
    "runtime/node/bin/node" "runtime/python/bin/python3" "runtime/platform-tools/adb" \
    "tools/lifecycle.py" "foundation/prep/bridge.py"; do
    [[ -e "$RES/$required" ]] || die "App 资源缺少 $required"
  done
  # The DMG must not ship vendor images or writer-owned flash material.
  if find "$RES" \( -name '*.img' -o -name '*.bin' -o -name '*.elf' -o -name '*.mbn' \
      -o -name 'abl-*.img' -o -name 'abl*.bin' -o -name 'abl-factory*' \
      -o -name 'self-built-abl*' -o -name 'devinfo*' -o -name 'userdata*' \) -print -quit | grep -q .; then
    die "App 资源中出现不应随包发布的镜像/ABL/devinfo/userdata 文件"
  fi
  local web_hash
  web_hash="$("$RUNTIME/python/bin/python3" - "$RES/dist/web-dist/manifest.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["web_dist_sha256"])
PY
)"
  log "打包 web-dist hash：$web_hash"
}

# -------------------------------------------------------------- signatures ---
sign_app() {
  log "签名 App（identity=${SIGN_IDENTITY}）"
  local sign_ok=0
  if codesign --force --deep --sign "$SIGN_IDENTITY" "$APP" >>"$OUT/build.log" 2>&1; then
    sign_ok=1
  else
    warn "codesign --deep 失败，改为只签主程序（嵌套 Python/Node 保持原状）"
    if codesign --force --sign "$SIGN_IDENTITY" "$APP/Contents/MacOS/Action5Workbench" >>"$OUT/build.log" 2>&1; then
      sign_ok=1
    fi
  fi
  if [[ "$sign_ok" == "1" ]]; then
    codesign -dv --verbose=2 "$APP" > "$OUT/codesign-app.txt" 2>&1 || true
    log "codesign：$(grep -m1 '^Authority=' "$OUT/codesign-app.txt" || grep -m1 'Signature' "$OUT/codesign-app.txt" || echo ad-hoc)"
    if codesign --verify --deep --strict "$APP" >>"$OUT/build.log" 2>&1; then
      log "codesign 校验通过：codesign --verify --deep --strict"
    else
      warn "codesign --verify --deep --strict 未通过（ad-hoc 嵌套内容常见；记录于 BUILD-INFO）"
    fi
    # Gatekeeper is expected to reject ad-hoc/not-notarized builds; record it.
    if spctl -a -t exec -vv "$APP" > "$OUT/spctl-app.txt" 2>&1; then
      log "spctl：accepted"
    else
      log "spctl：rejected（ad-hoc 未公证，符合预期）"
    fi
  else
    warn "App 未能完成签名，DMG 仍会生成但不会有签名"
  fi
}

# -------------------------------------------------------------------- dmg ----
build_dmg() {
  log "生成 DMG"
  local stage="$OUT/dmg-stage"
  rm -rf "$stage"
  mkdir -p "$stage"
  ditto "$APP" "$stage/$APP_NAME.app"
  ln -s /Applications "$stage/Applications"
  cp "$REPO/workbench/macos/开始使用.md" "$stage/开始使用.md"
  # Optional capability packages are kept outside the .app so they are visible
  # in Finder/DMG and can be selected directly by the import panel.
  mkdir -p "$stage/能力包/optional"
  cp "$REPO/dist/workbench-acceptance/optional/"*.tar.gz \
     "$REPO/dist/workbench-acceptance/optional/"*.sig \
     "$REPO/dist/workbench-acceptance/optional/release-public.pem" \
     "$REPO/dist/workbench-acceptance/optional/review-public.pem" \
     "$stage/能力包/optional/"
  cat > "$stage/能力包/README.md" <<'PKGREADME'
# 能力包（可选）

默认能力包（Foundation / a5CLI）随 App 自动安装，不需要在这里选择。

可选的「照片强化」「工程界面」在这里：

1. 先在 App 里进入「导入可选能力」。
2. 点「能力包」选择 `optional/a5-photo-enhance-*.tar.gz` 或 `optional/a5-devtools-ui-*.tar.gz`。
3. 点「签名」选择同名 `.sig` 文件。
4. 点「验证并导入」，回到左侧勾选后安装。

App 会同时校验包内容、签名和随包公钥 `release-public.pem`。
PKGREADME
  rm -f "$DMG"
  hdiutil create -volname "$APP_NAME" -srcfolder "$stage" -ov -format UDZO -fs HFS+ "$DMG" \
    >>"$OUT/build.log" 2>&1 || die "hdiutil 创建 DMG 失败"
  hdiutil verify "$DMG" >>"$OUT/build.log" 2>&1 || die "hdiutil verify 失败"
  if codesign --force --sign "$SIGN_IDENTITY" "$DMG" >>"$OUT/build.log" 2>&1; then
    log "DMG 签名完成"
  else
    warn "DMG 签名失败；SHA256SUMS 仍是唯一完整性凭证"
  fi
  verify_dmg_contents "$DMG"
  rm -rf "$stage"
}

verify_dmg_contents() {
  local dmg="$1"
  local mountpoint
  mountpoint="$(mktemp -d "${TMPDIR:-/tmp}/a5-dmg-check.XXXXXXXX")"
  if ! hdiutil attach -nobrowse -readonly -mountpoint "$mountpoint" "$dmg" >>"$OUT/build.log" 2>&1; then
    warn "无法挂载 DMG 做内容检查（hdiutil attach 失败）"
    rmdir "$mountpoint" 2>/dev/null || true
    return
  fi
  {
    echo "== DMG contents =="
    ls -la "$mountpoint"
    find "$mountpoint" -maxdepth 1 -name '*.app' -print
  } >> "$OUT/build.log"
  [[ -d "$mountpoint/$APP_NAME.app" ]] || { hdiutil detach "$mountpoint" >>"$OUT/build.log" 2>&1; die "DMG 内缺少 App"; }
  [[ -L "$mountpoint/Applications" ]] || { hdiutil detach "$mountpoint" >>"$OUT/build.log" 2>&1; die "DMG 内缺少 Applications 链接"; }
  [[ -f "$mountpoint/开始使用.md" ]] || { hdiutil detach "$mountpoint" >>"$OUT/build.log" 2>&1; die "DMG 内缺少 开始使用.md"; }
  [[ -d "$mountpoint/能力包/optional" ]] || { hdiutil detach "$mountpoint" >>"$OUT/build.log" 2>&1; die "DMG 内缺少 能力包/optional"; }
  if find "$mountpoint" \( -name '*.img' -o -name '*.bin' -o -name '*.elf' -o -name '*.mbn' \
      -o -name 'abl-*.img' -o -name 'abl*.bin' -o -name 'abl-factory*' \
      -o -name 'self-built-abl*' -o -name 'devinfo*' -o -name 'userdata*' \) -print -quit | grep -q .; then
    hdiutil detach "$mountpoint" >>"$OUT/build.log" 2>&1 || true
    die "DMG 中出现不应发布的镜像/ABL/devinfo/userdata 文件"
  fi
  hdiutil detach "$mountpoint" >>"$OUT/build.log" 2>&1 || warn "DMG 卸载失败：$mountpoint"
  log "DMG 内容检查通过（App + Applications 链接 + 开始使用.md，无镜像/ABL）"
}

# ---------------------------------------------------------------- outputs ----
write_outputs() {
  local web_hash=""
  if [[ -f "$RES/dist/web-dist/manifest.json" ]]; then
    web_hash="$("$RUNTIME/python/bin/python3" - "$RES/dist/web-dist/manifest.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["web_dist_sha256"])
PY
)"
  fi
  local built_at
  built_at="$(date '+%Y-%m-%d %H:%M:%S %Z')"
  {
    echo "version=$VERSION"
    echo "build_number=$BUILD_NUMBER"
    echo "built_at=$built_at"
    echo "node=$("$RUNTIME/node/bin/node" --version)"
    echo "python=$("$RUNTIME/python/bin/python3" --version 2>&1)"
    echo "adb=$("$RUNTIME/platform-tools/adb" version 2>/dev/null | head -2 | tr '\n' ' ')"
    echo "web_dist_sha256=$web_hash"
    echo "pyusb=$(grep -m1 '^pyusb=' "$OUT/python-deps.txt" 2>/dev/null | cut -d= -f2- || echo unknown)"
    echo "edlclient=$(grep -m1 '^edlclient=' "$OUT/python-deps.txt" 2>/dev/null | cut -d= -f2- || echo unknown)"
    echo "libusb=$(grep -m1 '^libusb=' "$OUT/python-deps.txt" 2>/dev/null | cut -d= -f2- || echo unknown)"
    echo "app=$APP"
    echo "dmg=$DMG"
    echo "sign_identity=$SIGN_IDENTITY"
    echo "codesign=$(grep -m1 '^Authority=' "$OUT/codesign-app.txt" 2>/dev/null || echo ad-hoc)"
    echo "gatekeeper=$(grep -m1 'rejected\|accepted' "$OUT/spctl-app.txt" 2>/dev/null || echo unknown)"
    echo "smoke_command=node workbench/macos/smoke-test.mjs"
  } > "$INFO"
  {
    if [[ -f "$DMG" ]]; then
      ( cd "$OUT" && shasum -a 256 "$(basename "$DMG")" )
    fi
    ( cd "$OUT" && shasum -a 256 "Action5 Workbench.app/Contents/MacOS/Action5Workbench" )
  } > "$OUT/SHA256SUMS"
  cat "$INFO"
  echo "---- SHA256SUMS ----"
  cat "$OUT/SHA256SUMS"
}

# ------------------------------------------------------------------- main ----
build_web_dist
ensure_node
ensure_python
ensure_platform_tools
build_app
assemble_resources
sign_app
if [[ "${A5_SKIP_DMG:-0}" != "1" ]]; then
  build_dmg
else
  log "A5_SKIP_DMG=1，跳过 DMG"
fi
write_outputs

log "构建完成"
echo "APP: $APP"
[[ -f "$DMG" ]] && echo "DMG: $DMG"
[[ -f "$WARNINGS" ]] && echo "WARNINGS: $WARNINGS"
exit 0
