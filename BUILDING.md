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
A5_VERSION=2026-12-01 bash workbench/macos/build.sh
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
./workbench/android/build.sh
```

The Firehose loader used for EDL is optional at build time. When it is absent,
the APK must not silently claim EDL write support; the build and release checks
fail closed for features that require it.

## Release verification

```sh
node workbench/verify-release.mjs --help
```

Do not commit build outputs under `dist/` or local material directories.
