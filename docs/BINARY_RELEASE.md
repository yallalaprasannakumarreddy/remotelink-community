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
- GitHub Actions passed all jobs at commit `63f4c0d` on 2026-12-10, including the Windows agent tests, native cross-build, and limited installer smoke on a fresh hosted Windows runner. It verified service startup/auto-start, installed agent self-test and IPC, provider registration and DLL path, then uninstall cleanup. It does not test the LogonUI provider UI, secure-desktop unlock, physical-phone pairing, tunnels, upgrades, or power behavior. The Windows 11 VM test remains historical and was not used for installation.
- The NumPy-free Windows image refactor was merged in commit `de724f9` on 2026-12-10. GitHub Actions runs #16 and #17 passed the Windows agent tests, native cross-build, Android build, and hosted Windows installer smoke. The current staged ZIP has not yet been rebuilt from this commit.
- The current Windows installer still fetches PyAV 19.0.2 from its lock. Its wheel contains FFmpeg built with GPL codecs, so it cannot be used for this MIT-licensed community distribution without changing the license and supplying the corresponding source. An isolated LGPL-only FFmpeg/libvpx replacement build is being validated. The extracted pywin32 per-file notices are present. Rebuild and re-audit the Windows package after the replacement wheel passes its hosted build and VP8 smoke test.

## Release gate

Before publishing downloadable binaries:

1. Finish validating the complete Android notice bundle and install the latest signed APK if a device check is needed; login and pairing have not been exercised.
2. Finish and verify the LGPL-only Windows PyAV build, integrate its wheel and source/notices into the Windows package, then re-audit the ZIP.
3. Exercise the provider UI, secure-desktop behavior, phone pairing, and remaining end-to-end Windows flows in a disposable VM.
4. Rebuild the Windows ZIP from reviewed source, compute final checksums, and scan release assets for credentials and private keys.
