// Root build file for the Action 5 Workbench Android shell.
// Plugin versions are pinned to the locally cached toolchain; do not raise one
// side without checking the other (AGP 8.13.2 / Kotlin 2.2.21 / Gradle 8.13).
plugins {
    id("com.android.application") version "8.13.2" apply false
    id("org.jetbrains.kotlin.android") version "2.2.21" apply false
}
