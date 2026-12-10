# Release preparation audit

Audit date: 2026-12-10

## Source publication

- This is a cleaned reconstruction copy, not the original Android 1.1.6 source. The Windows agent is a separate 1.1.0 component.
- The source project has an MIT license selected by its owner. The license and provenance note make clear that this is reconstructed work and is not an official vendor release.
- The public source tree excludes generated APKs, Windows native binaries, signing keys, local settings, logs, and the source recovery archives.
- Targeted checks found none of the specific owner credentials and local profile details supplied for this task. This check is not a mathematical guarantee that every possible secret is absent.

## Android

- On 2026-12-10, `:app:testDebugUnitTest` and `:app:assembleRelease` completed successfully.
- The staged release APK is signed with the new community key and verified with Android's signing tools. Its package ID is `com.remotelink.app.community`; it installs separately from the official app and the debug rebuild.
- APK SHA-256: `A70AF85F96DA5D6D7A7F79D6404195EE52DABA87D8734C37DB4132558FBE365D`.
- Signer certificate SHA-256: `a38ddef0f9063154b2fe5d6da2c7d2269c0a38672b56e75435976bf0757f887d`.
- The signing key and its DPAPI-protected password are outside this repository. The signed community APK was not installed on a phone during this audit because no phone was connected.
- Stream WebRTC's bundled native third-party notices still need artifact-level review before this APK is offered as a download.

## Windows

- The Windows x64/Python 3.12 test run in the clean Windows 11 VM passed 46 tests; one C++ interoperability test was skipped because `g++` is unavailable in the guest.
- The staged Windows ZIP contains the service and credential-provider executables plus the Python agent and extracted wheel license files.
- The full service and credential-provider installation, pairing, upgrade, and removal flow has not been verified in the VM. The Windows package is not cleared for public download.
- Final review of the exact Windows dependency wheel notices and bundled native libraries remains open.

## Publication status

- The source copy has no Git history or remote yet. CI runs are pending the first GitHub push.
- Publish the cleaned source repository without binary release assets. Keep the Android APK and Windows ZIP staged separately until the binary release gate in [docs/BINARY_RELEASE.md](docs/BINARY_RELEASE.md) is complete.
