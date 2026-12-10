# Windows agent source status

The Python agent source identifies as version 1.1.0 and protocol version 1. The Android client is a separate component at version 1.1.6. These version numbers do not need to match; the reconstructed Android client was observed working with the 1.1.0 agent in one test setup.

## What is present

- Python agent and tests under `remotelink_agent/` and `tests/`
- PowerShell installation and removal scripts
- C++ service-wrapper and credential-provider source under `windows-native/`
- `windows-native/build-provider.ps1`, which builds native binaries through WSL/MinGW

## What is missing or unverified

- The installer expects `native-bin/RemoteLinkSvc.exe` and `native-bin/RemoteLinkCredProv.dll`; these generated binaries are intentionally not committed.
- The Python test suite passed locally on Windows 11 with Python 3.12: 47 tests passed on 2026-12-09. GitHub Actions also passed the native cross-build, Windows agent tests, and a limited install smoke on a fresh hosted Windows runner at commit `63f4c0d` on 2026-12-10.
- The hosted smoke verifies a running auto-start service, its installed Python agent self-test and IPC status, credential-provider COM registration and DLL path, and uninstall cleanup. It does not activate the provider through LogonUI or test secure-desktop unlock, phone pairing, tunnel/network behavior, upgrades, firewall/startup behavior, or power controls. The end-to-end flow on a clean Windows 11 VM remains unverified.

The `install.ps1` script changes machine state: it may create a LocalSystem service, register a Windows credential provider, configure firewall/startup behavior, install Python dependencies, and download/configure a tunnel binary. Review the complete script and build artifacts before running it. Do not run it on a primary machine until the native build and install path have been reviewed and tested in a disposable environment.

The installer currently requires 64-bit x64 Python 3.12 and installs the pinned, hash-checked packages from `requirements-lock.txt`. For development, create a Python 3.12 x64 virtual environment, install `requirements-lock.txt` and `requirements-dev.txt`, then run `python -m pytest`. The native build helper requires WSL and may install MinGW packages using `sudo`; read the script before running it.
