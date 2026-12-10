# Release preparation audit

Audit date: 2026-12-10

## Source publication

- This is a cleaned reconstruction copy, not the original Android 1.1.6 source. The Windows agent is a separate 1.1.0 component.
- The source project has an MIT license selected by its owner. The license and provenance note make clear that this is reconstructed work and is not an official vendor release.
- The public source tree excludes generated APKs, Windows native binaries, signing keys, local settings, logs, and the source recovery archives.
- Targeted checks found none of the specific owner credentials and local profile details supplied for this task. This check is not a mathematical guarantee that every possible secret is absent.

## Android

- On 2026-12-10, after updating the WebRTC dependency, `:app:testDebugUnitTest` and `:app:assembleRelease` completed successfully. Kotlin compilation confirmed that the existing client code builds against the new `org.webrtc` API.
- The newly assembled community release APK was signed with the community key and verified with Android's signing tools. Its package ID is `com.remotelink.app.community`; it installs separately from the official app and debug rebuild. The APK is in `android-client/release-artifacts/RemoteLink-community-1.1.6-webrtc-150.7871.10.apk`.
- APK SHA-256: `E3FDCB61C5837B744A55822F8DD05B99FEC1708DF4D5FD74267ADF25176F4B1C`.
- Signer certificate SHA-256: `a38ddef0f9063154b2fe5d6da2c7d2269c0a38672b56e75435976bf0757f887d`.
- The signing key and its DPAPI-protected password are outside this repository. On 2026-12-10, the preceding community APK (SHA-256 `96ABB0303FB4261825EBFA04D41DEEF1360F8AE9765A9FACCC5E07F2B16B405C`) was installed on the authorized phone with `adb install -r`; package version `1.1.6` was top-resumed in `MainActivity` and the login screen was visible. No credentials were entered. The current notice-complete APK (SHA-256 `E3FDCB61C5837B744A55822F8DD05B99FEC1708DF4D5FD74267ADF25176F4B1C`) has not been installed. Login, pairing, and remote-control flows remain unverified for this WebRTC 150 build.
- The APK contains `assets/licenses/ANDROID_RUNTIME_NOTICES.md` (50,678 bytes; SHA-256 `D68C627A5600B2E04C290E99F25D431BBBA250457436C20A7BEB89A7B8467CB2`) with the locked runtime coordinate inventory and Apache-2.0, BSD-3-Clause, both SDK/project MIT texts, MPL-2.0 and font OFL texts, plus `assets/licenses/WEBRTC-v150.7871.10.md` (788,358 bytes). The pinned release identifies native source/build revisions and the upstream AAR checksum; the WebRTC bundle is tag-associated, but upstream does not state that it is generated from those exact binary inputs. This limitation is documented in `THIRD_PARTY_NOTICES.md`.

## Windows

- The Windows x64/Python 3.12 test run in the Windows 11 VM passed 46 tests; one C++ interoperability test was skipped because `g++` is unavailable in the guest.
- The staged Windows ZIP contains the service and credential-provider executables plus the Python agent and extracted wheel license files.
- The staged Windows payload matched the files prepared for VM testing by SHA-256. The full service and credential-provider installation, pairing, upgrade, and removal flow has not been verified. The current VM is not a clean test environment, so no installer changes were made there. The Windows package is not cleared for public download.
- Final review of the exact Windows dependency wheel notices and bundled native libraries remains open. The locked `av` 19.0.2 wheel is downloaded from PyPI by the installer; it bundles FFmpeg DLLs including x264 and x265, but no notices for those libraries. PyAV metadata labels its own project BSD-3-Clause, while an upstream issue reports GPL-enabled wheel builds. Verify the wheel's exact terms and corresponding source/notices before publishing the Windows package.

## Publication status

- The cleaned source copy is public at [yallalaprasannakumarreddy/remotelink-community](https://github.com/yallalaprasannakumarreddy/remotelink-community). It is a reconstructed community project, not an official vendor release.
- GitHub Actions passed on 2026-12-10 for commit `f5b7e98`: Android unit tests and debug APK build, plus Windows agent tests.
- No APK or Windows ZIP is attached to a GitHub release. Keep the staged binaries separate until the gates in [docs/BINARY_RELEASE.md](docs/BINARY_RELEASE.md) are complete.
- The repository scan found no matches for the specific credentials and local profile details supplied for this task. This targeted check is not a mathematical guarantee that every possible secret is absent.
