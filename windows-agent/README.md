# Windows agent source

This is the source snapshot for the separate Windows RemoteLink agent. It identifies as version 1.1.0 with protocol version 1. The Android client version is independent.

See [`../docs/WINDOWS_AGENT.md`](../docs/WINDOWS_AGENT.md) for prerequisites, build status, and installation limitations. The repository contains Python and native C++ source but omits generated native binaries required by the current installer. A clean Windows install has not been verified from this copy.
# Windows agent development

Use 64-bit x64 Python 3.12. The installer consumes the hash-pinned `requirements-lock.txt`; update its direct pins in `requirements-pins.txt` and regenerate the lock before changing runtime versions. To run the test suite in a virtual environment, install `requirements-lock.txt` and then `requirements-dev.txt` before running `python -m pytest`.
