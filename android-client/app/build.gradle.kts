import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "com.remotelink"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.remotelink.app"
        minSdk = 34          // Android 14+: the target phone runs Android 16 (API 36)
        targetSdk = 36
        versionCode = 8
        versionName = "1.1.6"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }   // real phones + emulator; drop x86_64 to shrink the APK
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".rebuild"
            versionNameSuffix = "-rebuild"
            resValue("string", "app_name", "RemoteLink")
        }
        release {
            // Keep community builds separate from the official package and its updates.
            applicationIdSuffix = ".community"
            isMinifyEnabled = false
            // Keep release artifacts unsigned by default. Sign them with the owner's private
            // release key outside version control before publishing; never reuse the debug key.
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures { compose = true }
    packaging { resources { excludes += "/META-INF/{AL2.0,LGPL2.1}" } }
    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}

// Freeze the resolved runtime graph in app/gradle.lockfile so release builds are reproducible.
configurations.configureEach {
    resolutionStrategy.activateDependencyLocking()
}

kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }

dependencies {
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.ui.graphics)
    implementation(libs.compose.foundation)
    implementation(libs.compose.material3)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.okhttp)
    implementation(libs.coroutines.android)
    implementation(libs.stream.webrtc)

    testImplementation("junit:junit:4.13.2")
}

