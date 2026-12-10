# Contributing

Thanks for helping improve the reconstructed RemoteLink client. Please keep changes clear about which component they affect: Android client or Windows agent.

## Before opening a pull request

- Explain the issue and test device/Windows configuration.
- Run the Android unit tests and build when changing Android code.
- Run the Windows Python tests when changing the agent; note that native Windows service and credential-provider behavior is not currently verified from this clean source copy.
- Do not include APKs, decompiled vendor output, personal configuration, pairing data, tunnel URLs, signing keys, logs, or generated build artifacts.
- Do not claim compatibility beyond the devices and versions actually tested.

The RemoteLink project code is licensed under MIT. Third-party dependencies retain their upstream licenses; check `THIRD_PARTY_NOTICES.md` before adding or redistributing dependencies.

