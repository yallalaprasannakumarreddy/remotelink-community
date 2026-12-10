# Downloadable binary release status

The public source repository is being prepared separately from downloadable installers. The APK and Windows ZIP staged for this project are **not yet cleared for a public binary release**.

## Android

- After migrating to WebRTC 150.7871.10, Android unit tests and `:app:assembleRelease` passed on 2026-12-10. The code compiles against the replacement `org.webrtc` API.
- The signed APK is at `android-client/release-artifacts/RemoteLink-community-1.1.6-webrtc-150.7871.10.apk`, package ID `com.remotelink.app.community`, version `1.1.6`, SHA-256 `E3FDCB61C5837B744A55822F8DD05B99FEC1708DF4D5FD74267ADF25176F4B1C`.
- The certificate fingerprint is recorded in the release audit. The private key and its password are stored outside this repository; never upload either one.
- The preceding community APK (SHA-256 `96ABB0303FB4261825EBFA04D41DEEF1360F8AE9765A9FACCC5E07F2B16B405C`) was installed on the authorized phone on 2026-12-10; package version `1.1.6` was top-resumed in `MainActivity` and the login screen was visible. No credentials were entered. This notice-complete APK (SHA-256 `E3FDCB61C5837B744A55822F8DD05B99FEC1708DF4D5FD74267ADF25176F4B1C`) has not been installed. Login, pairing, and remote-control flows remain unverified.
- The APK packages `ANDROID_RUNTIME_NOTICES.md` (50,678 bytes; SHA-256 `D68C627A5600B2E04C290E99F25D431BBBA250457436C20A7BEB89A7B8467CB2`) with every locked coordinate and the Apache-2.0, BSD-3-Clause, SDK and RemoteLink project MIT, MPL-2.0, and font OFL texts, plus the tag-associated WebRTC native notice file. The upstream WebRTC workflow does not confirm that its notice inventory was generated from the exact binary inputs. Treat that bundle as tag-associated documentation, not a binary-verified SBOM. See `THIRD_PARTY_NOTICES.md`.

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
