# License and provenance

The project owner selected the MIT License for the RemoteLink project code in this cleaned copy. See the root `LICENSE` file. The copyright line uses the project-owner role and does not publish a personal name, username, email address, or account identifier.

The Android and Windows source trees in the recovered materials did not include their own license files. The owner has requested this copy be released under MIT. This file records that project decision; it does not independently establish ownership of any source reconstructed from an APK or other upstream material. Third-party dependencies and bundled fonts are not relicensed by this choice; they retain their upstream terms.

`THIRD_PARTY_NOTICES.md` records the bundled font licenses and dependency findings. Android dependencies are locked, and the resolved graph is listed in `docs/ANDROID_RUNTIME_COMPONENTS.txt`. Windows dependencies are pinned with hashes for x64 Python 3.12 and listed in `docs/WINDOWS_RUNTIME_COMPONENTS.md`. The exact WebRTC native notices, pywin32 file-level notices, and NumPy wheel-bundled library notices still need review before distributing binaries. This copy includes source, fonts, Gradle Wrapper JAR, and dependency lock files, but no built APK, dependency AAR, Python wheel, installer, or Windows native binary.
