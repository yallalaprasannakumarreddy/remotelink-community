# Third-party software and asset notices

The root `LICENSE` covers only the RemoteLink project code in this repository. It does not change the terms of third-party packages or bundled assets.

## Bundled fonts

These font files are included in the Android source tree. Their complete SIL Open Font License 1.1 texts are copied into `licenses/fonts/` and apply to the font software, not the rest of this project.

| Font files | Attribution | License |
| --- | --- | --- |
| Barlow Semi Condensed Medium and Regular | Copyright 2017 The Barlow Project Authors, https://github.com/jpt/barlow | SIL OFL 1.1; see `licenses/fonts/Barlow-Semi-Condensed-OFL.txt` |
| Chakra Petch Medium and SemiBold | Copyright 2018 The Chakra Petch Project Authors, https://github.com/m4rc1e/Chakra-Petch | SIL OFL 1.1; see `licenses/fonts/Chakra-Petch-OFL.txt` |

## Android dependencies

The Android build downloads these dependencies; their source or binary packages are not vendored in this repository. Direct versions are pinned in `android-client/gradle/libs.versions.toml`, and the resolved graph is pinned in `android-client/app/gradle.lockfile`. The direct dependencies use Apache-2.0 terms unless noted.

| Component | License / note |
| --- | --- |
| Android Gradle Plugin, AndroidX / Jetpack Compose, Kotlin, and kotlinx.coroutines | Apache-2.0 |
| OkHttp | Apache-2.0 |
| WebRTC Android SDK 150.7871.10 (`io.github.webrtc-sdk:android`) | WebRTC and bundled component notices are included in `android-client/app/src/main/assets/licenses/WEBRTC-v150.7871.10.md`; preserve them when redistributing the APK. See provenance notes below. |
| JUnit 4.13.2 (tests only) | EPL-1.0 |
| Gradle Wrapper JAR | Apache-2.0; build bootstrap only, not included in the application at runtime. See https://github.com/gradle/gradle |

The 2026-12-09 release runtime graph resolved to 97 Maven components; see [`docs/ANDROID_RUNTIME_COMPONENTS.txt`](docs/ANDROID_RUNTIME_COMPONENTS.txt). POM metadata declared Apache-2.0 for 96 components. `com.google.guava:listenablefuture:1.0` has no license field in its cached POM; the upstream Guava project is Apache-2.0. See https://github.com/google/guava/blob/master/LICENSE.

### WebRTC native library provenance and notices

The Android client uses `io.github.webrtc-sdk:android:150.7871.10` (`org.webrtc` namespace). The signed upstream Android release identifies WebRTC source `webrtc-sdk/webrtc@45da21b2e4`, build source `webrtc-sdk/webrtc-build@deee331`, and wrapper `webrtc-sdk/libwebrtc-wrapper@5841494`; its release workflow downloads AARs from the corresponding `webrtc-build` release and verifies their SHA-256 files. The upstream unprefixed `libwebrtc.aar` checksum is `d6cdb0a6fcbd8aa3adc0e2dbbcd2c8d9934ed7ec9d60baf7e082ee7c5298e257`.

This repository bundles the notice file from the matching `webrtc-sdk/android` tag `v150.7871.10` at `Licenses/WEBRTC.md`, copied without modification to the app assets. Upstream associates that notice file with the tag, but its release workflow does not state that the file is machine-generated from the exact native binary or build inputs. It is therefore included as the tag-associated third-party notice bundle, not represented as a binary-verified SBOM. Source: https://github.com/webrtc-sdk/android/releases/tag/v150.7871.10 and https://github.com/webrtc-sdk/android/blob/v150.7871.10/Licenses/WEBRTC.md.

## Windows Python dependencies

The Windows agent declares dependencies in `windows-agent/requirements.txt`. The installer uses the Python 3.12 Windows x64 hash lock in `windows-agent/requirements-lock.txt`; direct pins used to regenerate it are recorded in `requirements-pins.txt`. `docs/WINDOWS_RUNTIME_COMPONENTS.md` records the versions and license fields for the locked graph. These metadata fields do not replace review of package license files or bundled native libraries. No Python wheels are included here.

| Package | Upstream license information |
| --- | --- |
| aiohttp | Apache-2.0 OR MIT |
| aiortc, av (PyAV), psutil | BSD-3-Clause for the Python projects. The locked PyAV wheel also bundles FFmpeg libraries; the upstream FFmpeg build project lists x264 and x265, and a PyAV upstream issue reports GPL-enabled wheel builds. Review the exact wheel configuration, source and notices, and distribution obligations before publishing a Windows binary. See https://github.com/PyAV-Org/pyav-ffmpeg and https://github.com/PyAV-Org/PyAV/issues/2270. |
| mss | MIT |
| NumPy | BSD-3-Clause; binary wheels may include separately licensed bundled libraries. See https://numpy.org/doc/stable/license.html |
| Pillow | HPND (Historical Permission Notice and Disclaimer); inspect the selected release's license files |
| cryptography | Apache-2.0 OR BSD-3-Clause |
| bcrypt | Apache-2.0 |
| PyJWT, pycaw, comtypes | MIT |
| pystray | LGPL-3.0-or-later |
| pywin32 | Mixed licenses; its source-tree license files and file-level notices are authoritative. See https://github.com/mhammond/pywin32 |

## Distribution guidance

This repository does not include Android AARs, Windows wheels, installers, or generated application binaries. It includes the Gradle Wrapper JAR for building and the font files listed above. If you publish a built APK or Windows package, inspect the selected artifacts' license and notice files (including transitive and bundled native components), and ship all notices required by those artifacts. Do not describe the component reports as a complete binary-release bill of materials until that artifact-level review is finished.

Project license and provenance scope are described in `LICENSE-STATUS.md`.
