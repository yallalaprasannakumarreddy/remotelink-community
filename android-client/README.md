# Android client source

This is the reconstructed Android client source for RemoteLink 1.1.6. It is based on an available 1.1.1 Kotlin source tree and behavior inferred from the 1.1.6 APK; it is not the exact original source.

Build and test instructions are in [`../docs/ANDROID_BUILD.md`](../docs/ANDROID_BUILD.md). The debug variant uses package ID `com.remotelink.app.rebuild`, version name `1.1.6-rebuild`, and launcher label `RemoteLink`. The community release variant uses package ID `com.remotelink.app.community`, so it installs separately from both the debug rebuild and official `com.remotelink.app`.

Do not use the debug signing setup for production distribution. The reconstruction limits and the license status are documented at the repository root.
