# Downloadable binary release status

The public source repository is being prepared separately from downloadable installers. The APK and Windows ZIP staged for this project are **not yet cleared for a public binary release**.

## Android

- Android unit tests and `:app:assembleRelease` passed on 2026-12-10.
- The staged APK is signed with the new community key, package ID `com.remotelink.app.community`, version `1.1.6`, and SHA-256 `A70AF85F96DA5D6D7A7F79D6404195EE52DABA87D8734C37DB4132558FBE365D`.
- The certificate fingerprint is recorded in the release audit. The private key and its password are stored outside this repository; never upload either one.
- The signed community package was not installed on a phone during this audit because no phone was connected. Earlier testing covered the debug rebuild, which is a different signed package.
- The Android dependency report is not a complete artifact notice. Stream WebRTC's AAR bundles native WebRTC code and patches; finish collecting the applicable native third-party notices and include the required license texts with the APK before distributing it.

## Windows

- The staged x64 ZIP contains the Python agent, `RemoteLinkSvc.exe`, `RemoteLinkCredProv.dll`, installer scripts, and extracted Python wheel license files.
- The clean Windows 11 VM test suite passed 46 tests; the C++/Python interoperability test was skipped because `g++` is unavailable in that guest.
- The full Windows service and credential-provider install, upgrade, pairing, and removal flow has not been verified in the VM. Do not recommend running the installer on a primary machine yet.
- The ZIP downloads Python packages using the hash lock. The included license files still need a final applicability review for the exact wheel contents and native libraries.

## Release gate

Before publishing downloadable binaries:

1. Complete the artifact-level Android WebRTC and Windows dependency notice review.
2. Install and exercise the signed Android APK on a clean phone.
3. Complete the Windows installer, service, credential-provider, pairing, and removal checks in the disposable VM.
4. Rebuild the Windows ZIP from the reviewed source, compute final checksums, and scan the release assets for credentials and private keys.
