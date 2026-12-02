// Action 5 Workbench — Android shell.
//
// The APK is built with a local, pinned toolchain (JDK 21, Android SDK 36,
// Gradle 8.13, AGP 8.13.2, Kotlin 2.2.21).  See build.sh for the exact
// environment and release/WORKBENCH_ANDROID_CP2_2026-12-01.md for the record.
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "Action5Workbench"
include(":app")
