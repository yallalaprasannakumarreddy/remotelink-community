# Third-party software and asset notices

The root `LICENSE` covers only the RemoteLink project code in this repository. It does not change the terms of third-party packages or bundled assets.

The Android APK also carries the complete owner-selected RemoteLink MIT license text in its runtime notice screen.

## Bundled fonts

These font files are included in the Android source tree. Their complete SIL Open Font License 1.1 texts are copied into `licenses/fonts/` and apply to the font software, not the rest of this project.

| Font files | Attribution | License |
| --- | --- | --- |
| Barlow Semi Condensed Medium and Regular | Copyright 2017 The Barlow Project Authors, https://github.com/jpt/barlow | SIL OFL 1.1; see `licenses/fonts/Barlow-Semi-Condensed-OFL.txt` |
| Chakra Petch Medium and SemiBold | Copyright 2018 The Chakra Petch Project Authors, https://github.com/m4rc1e/Chakra-Petch | SIL OFL 1.1; see `licenses/fonts/Chakra-Petch-OFL.txt` |

## Android dependencies

The Android build downloads these dependencies; their source or binary packages are not vendored in this repository. Direct versions are pinned in `android-client/gradle/libs.versions.toml`, and the resolved graph is pinned in `android-client/app/gradle.lockfile`.

| Component | License / note |
| --- | --- |
| 95 AndroidX, Kotlin, kotlinx, OkHttp/Okio, and related runtime Maven components | Apache-2.0 per resolved POM metadata; the APK packages the complete license text and coordinate inventory in `android-client/app/src/main/assets/licenses/ANDROID_RUNTIME_NOTICES.md`. |
| `com.google.guava:listenablefuture:1.0` | Its POM omits the license field; upstream Guava uses Apache-2.0. The full text and this metadata limitation are recorded in the packaged Android runtime notices. |
| WebRTC Android SDK 150.7871.10 (`io.github.webrtc-sdk:android`) | The artifact POM declares BSD-3-Clause; the tagged upstream repository LICENSE is MIT. Both texts and attribution are included in the packaged Android runtime notices. Its native WebRTC component bundle is in `WEBRTC-v150.7871.10.md`; see provenance caveat below. |
| OkHttp 4.12.0 Public Suffix List data | MPL-2.0. The embedded OkHttp notice and complete MPL text are included in the packaged Android runtime notices. |
| Bundled Barlow and Chakra Petch fonts | SIL OFL 1.1; full texts and attributions are included in the packaged Android runtime notices and copied under `licenses/fonts/`. |
| JUnit 4.13.2 (tests only) | EPL-1.0 |
| Gradle Wrapper JAR | Apache-2.0; build bootstrap only, not included in the application at runtime. See https://github.com/gradle/gradle |

The 2026-12-10 release runtime graph resolved to 97 modules, including the metadata-only Compose BOM platform constraint; see [`docs/ANDROID_RUNTIME_COMPONENTS.txt`](docs/ANDROID_RUNTIME_COMPONENTS.txt). Of these, 95 POMs declare Apache-2.0, one declares BSD-3-Clause, and the `listenablefuture:1.0` POM omits a license field. Its upstream license is Apache-2.0. Full texts and the exact coordinate inventory are bundled in `android-client/app/src/main/assets/licenses/ANDROID_RUNTIME_NOTICES.md`.

### WebRTC native library provenance and notices

The Android client uses `io.github.webrtc-sdk:android:150.7871.10` (`org.webrtc` namespace). The signed upstream Android release identifies WebRTC source `webrtc-sdk/webrtc@45da21b2e4`, build source `webrtc-sdk/webrtc-build@deee331`, and wrapper `webrtc-sdk/libwebrtc-wrapper@5841494`; its release workflow downloads AARs from the corresponding `webrtc-build` release and verifies their SHA-256 files. The upstream unprefixed `libwebrtc.aar` checksum is `d6cdb0a6fcbd8aa3adc0e2dbbcd2c8d9934ed7ec9d60baf7e082ee7c5298e257`.

This repository bundles the notice file from the matching `webrtc-sdk/android` tag `v150.7871.10` at `Licenses/WEBRTC.md`, copied without modification to `android-client/app/src/main/assets/licenses/WEBRTC-v150.7871.10.md`. Upstream associates that notice file with the tag, but its release workflow does not state that the file is machine-generated from the exact native binary or build inputs. It is therefore included as the tag-associated third-party notice bundle, not represented as a binary-verified SBOM. Source: https://github.com/webrtc-sdk/android/releases/tag/v150.7871.10 and https://github.com/webrtc-sdk/android/blob/v150.7871.10/Licenses/WEBRTC.md.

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
