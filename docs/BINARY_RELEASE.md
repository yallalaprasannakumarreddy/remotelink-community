# Downloadable binary release status

The public source repository is being prepared separately from downloadable installers. The APK and Windows ZIP staged for this project are **not yet cleared for a public binary release**.

## Android

- Android unit tests and `:app:assembleRelease` passed on 2026-12-10.
- The staged APK is signed with the new community key, package ID `com.remotelink.app.community`, version `1.1.6`, and SHA-256 `A70AF85F96DA5D6D7A7F79D6404195EE52DABA87D8734C37DB4132558FBE365D`.
- The certificate fingerprint is recorded in the release audit. The private key and its password are stored outside this repository; never upload either one.
- The signed community package was installed on a connected Android phone on 2026-12-10. Package version `1.1.6` and launch of the main screen were verified; it opened to the login screen. Login, pairing, and remote-control flows remain unverified, and no credentials were entered.
- The Android dependency report is not a complete artifact notice. The Stream WebRTC 1.3.10 AAR and APK bundle native WebRTC libraries but contain no corresponding third-party notice text; their exact source revision is not identified by the AAR/POM. Pin that revision and include its applicable notices before distributing the APK.

## Windows

- The staged x64 ZIP contains the Python agent, `RemoteLinkSvc.exe`, `RemoteLinkCredProv.dll`, installer scripts, and extracted Python wheel license files.
- The Windows 11 VM test suite passed 46 tests; the C++/Python interoperability test was skipped because `g++` is unavailable in that guest. The staged installer payload matched the prepared test payload by SHA-256.
- The full Windows service and credential-provider install, upgrade, pairing, and removal flow has not been verified. The current VM is not a clean test environment, so it was left unchanged. Do not recommend running the installer on a primary machine yet.
- The ZIP downloads Python packages using the hash lock. The locked `av` 19.0.2 PyPI wheel bundles FFmpeg DLLs including x264 and x265, without notices for those libraries. PyAV metadata labels its own project BSD-3-Clause, while an upstream issue reports GPL-enabled wheel builds. Verify the exact wheel's terms and corresponding source/notices before publishing the Windows package.

## Release gate

Before publishing downloadable binaries:

1. Complete the artifact-level Android WebRTC and Windows dependency notice review.
2. Install and exercise the signed Android APK on a clean phone.
3. Complete the Windows installer, service, credential-provider, pairing, and removal checks in the disposable VM.
4. Rebuild the Windows ZIP from the reviewed source, compute final checksums, and scan the release assets for credentials and private keys.
