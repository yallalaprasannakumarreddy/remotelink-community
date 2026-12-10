# Android build and test

## Requirements

- JDK 17
- Android SDK Platform 36 and Build Tools 36
- Android Studio (recommended) or the included Gradle wrapper
- A test phone running Android 14 or later for installation; the app's `minSdk` is 34
- ADB only if installing from the command line

Android Studio can set up the SDK and device drivers. If building from a shell, ensure `ANDROID_SDK_ROOT` points to your SDK installation or set `sdk.dir` in a local `local.properties` file. Do not commit `local.properties`.

## Build and tests

From the repository root:

```powershell
cd android-client
.\gradlew.bat :app:testDebugUnitTest
.\gradlew.bat :app:assembleDebug
```

The debug APK is written to `app/build/outputs/apk/debug/app-debug.apk`. The debug variant uses package ID `com.remotelink.app.rebuild`, version name `1.1.6-rebuild`, and launcher label `RemoteLink`.

Install on a test device:

```powershell
adb devices
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

`-r` updates an existing installation only when the signing certificate matches. The debug key is local to each development environment; do not commit it. A fresh install uses `adb install <apk>`.

The release build is unsigned by default. `assembleRelease` produces an unsigned APK; do not upload that file as an installable release. For direct downloads, sign it with a privately controlled release key using Android `apksigner`, then verify the signature. For Google Play, upload a signed Android App Bundle and use Play App Signing. Keep all private key files and passwords outside the repository and backups; never use the debug key to sign a public release. Test the signed artifact on a clean device before publishing it.

## Scope and limitations

This is a best-effort reconstruction using the available 1.1.1 Android source plus behavior inferred from an APK. It is not the exact original Kotlin source. The reconstructed client was tested against one Windows agent/device pair; test your own pairing, discovery, screen stream, input, and power controls before relying on it.
