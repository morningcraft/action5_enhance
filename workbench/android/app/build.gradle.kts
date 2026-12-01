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
        versionCode = 20261201
        versionName = "2026-12-01"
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
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    // Test-only: JUnit for the USB/server rules, Gson to parse the shared
    // workbench/contract.json and HTTP responses in JVM tests.  Neither
    // dependency is packaged into the APK.
    testImplementation("junit:junit:4.13.2")
    testImplementation("com.google.code.gson:gson:2.11.0")
}
