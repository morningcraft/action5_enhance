import org.jetbrains.kotlin.gradle.dsl.JvmTarget

// The Android shell is deliberately dependency-free: platform Activity/WebView/
// USB Host only, no AndroidX, no Compose.  The only test dependency is JUnit so
// the pure USB classification rules can run on the JVM.
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "dev.action5.workbench"
    compileSdk = 36
    buildToolsVersion = "35.0.0"

    defaultConfig {
        applicationId = "dev.action5.workbench"
        minSdk = 26
        targetSdk = 35
        // Monotonic internal build code; the user-visible version is semantic.
        versionCode = 202612010
        versionName = "0.4.0"
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
            isDebuggable = true
        }
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        buildConfig = false
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
        unitTests.all {
            // AblPatcherTest exercises the real LZMA1 encoder with a 16 MiB
            // dictionary and BT4 match finder (~190 MiB encoder memory).
            it.maxHeapSize = "1g"
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    // Runtime: XZ for Java 1.10 (public domain) provides the LZMA1 encoder and
    // decoder used by AblPatcher to derive the CP4 engineering ABL from the
    // device's own stock ABL partition (APK asset-free).  Pinned as a local jar
    // so the offline build is reproducible; see app/libs/NOTICE-xz-1.10.txt.
    implementation(files("libs/xz-1.10.jar"))

    // Test-only: JUnit for the USB/server rules, Gson to parse the shared
    // workbench/contract.json and HTTP responses in JVM tests.  Neither
    // dependency is packaged into the APK.
    testImplementation("junit:junit:4.13.2")
    testImplementation("com.google.code.gson:gson:2.11.0")
}
