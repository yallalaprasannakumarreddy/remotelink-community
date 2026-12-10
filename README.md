# RemoteLink Community — source reconstruction

This repository is a cleaned copy of a reconstructed RemoteLink Android client and a separate Windows agent source snapshot. It is intended as a starting point for review and community development. It is **not** the original Android 1.1.6 source and is not an official vendor release.

## Current status

- Android client: reconstructed Kotlin source, version 1.1.6. Debug builds use `com.remotelink.app.rebuild`; community release builds use `com.remotelink.app.community`. Both display as `RemoteLink` and install separately from the official app.
- Windows agent: separate source snapshot, version 1.1.0, protocol version 1.
- The Android rebuild connected to and passed basic remote-control checks with one Windows 11 agent. This does not establish compatibility with every device or a clean-install workflow.
- Android builds from this repository have been built and installed on one Android phone. Review and test before relying on the software.
- The Windows source contains Python and C++ code. Its native service and credential-provider binaries are intentionally not included, and a fresh Windows install from this repository has not been verified.
- This source repository omits the phone APK, decompiled APK output, old recovery archive, signing keys, and generated APKs. A signed Android package and a Windows ZIP are staged separately; see [binary release status](docs/BINARY_RELEASE.md). They are not part of this source publication.

## Build the Android client

1. Install JDK 17 and Android SDK Platform/Build Tools 36.
2. Open `android-client` in Android Studio, or use the Gradle wrapper from that folder.
3. Run the unit tests and build a debug APK:

   ```powershell
   cd android-client
   .\gradlew.bat :app:testDebugUnitTest
   .\gradlew.bat :app:assembleDebug
   ```

4. Find the APK at `android-client/app/build/outputs/apk/debug/app-debug.apk`.
5. Install it on a test phone with Android Debug Bridge (ADB):

   ```powershell
   adb install -r .\app\build\outputs\apk\debug\app-debug.apk
   ```

   The debug package ID is `com.remotelink.app.rebuild`; it installs as a separate app and displays as `RemoteLink`. The community release package ID is `com.remotelink.app.community`. Neither can update an installation with package ID `com.remotelink.app`.

See [Android build and test instructions](docs/ANDROID_BUILD.md). For repository setup, see [GitHub publishing instructions](docs/GITHUB_PUBLISHING.md).

See [release preparation audit](RELEASE_AUDIT.md) for the privacy, package, licensing, and build checks recorded for this copy.

See [downloadable binary release status](docs/BINARY_RELEASE.md) before publishing any APK or Windows installer.

## Continuous integration

The GitHub Actions workflow in `.github/workflows/ci.yml` runs Android unit tests plus a debug build on a hosted Linux runner, and the Windows agent's Python tests on a hosted Windows runner. It does not install the agent as a Windows service, test credential-provider or power/unlock behavior, or reach a phone over USB. Those checks require a disposable Windows machine and a reachable test phone.

## Windows agent

The Windows agent is a separate component and does not share the Android app's version number. The source snapshot identifies itself as 1.1.0. Start with [Windows source status](docs/WINDOWS_AGENT.md). **Do not run `windows-agent/install.ps1` as a first step:** it installs a Windows service and credential provider, configures firewall/startup behavior, and may download a tunnel binary. The native binaries expected by the installer are not included in this repository.

## Security

RemoteLink can send keyboard/mouse input, launch applications, and request system power or unlock actions. Review the code and permissions before building or running it. Never commit account credentials, pairing data, tunnel endpoints, private keys, local configuration, or logs. See [.gitignore](.gitignore) and [security notes](SECURITY.md).

## License and redistribution

The project code in this copy is licensed under MIT; see [LICENSE](LICENSE). Third-party dependencies and bundled fonts retain their own licenses. See [LICENSE-STATUS.md](LICENSE-STATUS.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); a built application's exact transitive dependency notices still need to be checked before binary redistribution.


