# Building and testing

## Common requirements

- Python 3.10+ and Node.js 22+ for tests and the shared frontend.
- macOS builds: Apple Silicon, macOS 13+, Xcode Command Line Tools.
- Android builds: JDK 21, Android SDK (compileSdk 36, build-tools 35.0.0),
  Gradle 8.x.

No vendor firmware, Firehose loader, ABL image or private signing key is
committed to this repository.

## Shared frontend

```sh
node workbench/build-web-dist.mjs
node tests/test_contract.mjs
node tests/test_web_dist.mjs
```

## Host-side tests

```sh
PYTHONPATH=tests python3 -m unittest discover -s tests -p 'test_prep*.py'
node --test tests/workbench_prep_http.test.mjs tests/workbench_prep_process.test.mjs
```

Some tests use a locally obtained stock ABL fixture and skip when it is absent.
That fixture is proprietary and is intentionally not in the repository.

## macOS DMG

`workbench/macos/build.sh` downloads/stages a portable Node.js, Python and adb,
then builds the Swift app and DMG. A local Python environment is not needed by
end users.

```sh
A5_VERSION=0.5.1 A5_RELEASE_DATE=2026-12-07 bash workbench/macos/build.sh
```

The optional EDL path needs a Firehose loader. Put it outside the repository and
select it through the Workbench material directory or `A5_EDL_LOADER`. EDL
features remain unavailable without it; the rest of the Workbench still builds.

## Android APK

Set the Android toolchain explicitly or have it on `PATH`:

```sh
export JAVA_HOME=/path/to/jdk-21
export ANDROID_HOME=/path/to/android-sdk
export GRADLE_BIN=/path/to/gradle
export A5_VERSION=0.5.1
export A5_RELEASE_DATE=2026-12-07
./workbench/android/build.sh
```

Version and date are required (no defaults): the output name, the APK
`versionName` and the source tree must agree, and an existing artifact is never
overwritten silently (`A5_OVERWRITE=1` to force). The build also rebuilds
`dist/web-dist` from `workbench/web`, then verifies the bundled package set
with Node Ed25519 (release key signs default packages and `build.json`;
optional packages may be signed by release or capability key). Node is required.

The Firehose loader used for EDL is optional at build time. When it is absent,
the APK must not silently claim EDL write support; the build and release checks
fail closed for features that require it.

### Release signing (v3.2 hybrid)

The default build is a local debug APK. For the public release artifact build a
non-debuggable APK and sign it with APK Signature Scheme v3.2 hybrid
(EC P-384 + ML-DSA-65):

```sh
export A5_ANDROID_SIGN=hybrid
export A5_SIGNING_JAVA_HOME="$HOME/tools/jdk-25.0.5.1+2/Contents/Home"
export A5_APKSIGNER="$ANDROID_HOME/build-tools/37.0.0/apksigner"
export A5_SIGNING_DIR="$HOME/.config/action5-enhance/signing/android-release-v1"
./workbench/android/build.sh
```

Requirements: JDK 24+ for ML-DSA key handling, Android build-tools 37.0.0+ for
v3.2 signing, and the legacy/hybrid/PQC keystores, password files and lineage
files under `A5_SIGNING_DIR`. Key generation, fingerprints, backup rules and
migration (old debug builds cannot be upgraded in place) are documented in
`release/ANDROID_SIGNING.md`. The build fails if the v3.2 block or the hybrid
PQC signer is missing.

## Release verification

```sh
node workbench/verify-release.mjs --help
```

Do not commit build outputs under `dist/` or local material directories.
