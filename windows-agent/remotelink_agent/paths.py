"""Filesystem locations: per-user data under %APPDATA%\\RemoteLink, machine-wide data under %ProgramData%\\RemoteLink."""
from __future__ import annotations

import os
from pathlib import Path


def app_dir() -> Path:
    override = os.environ.get("REMOTELINK_HOME")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "RemoteLink"


def shared_dir() -> Path:
    """Machine-wide state shared by the RemoteLink service (LocalSystem) and the user-session agent."""
    override = os.environ.get("REMOTELINK_SHARED")
    if override:
        return Path(override)
    return Path(os.environ.get("ProgramData") or "/var/lib") / "RemoteLink"


def use_shared() -> bool:
    """True once the service installer has migrated to machine-wide state (marker file), or when
    REMOTELINK_SHARED is set explicitly (development/tests)."""
    return bool(os.environ.get("REMOTELINK_SHARED")) or (shared_dir() / "MACHINE_SCOPE").exists()


def state_dir() -> Path:
    """Where secrets.bin and config.json live: machine-wide when the service is installed, else per-user."""
    return shared_dir() if use_shared() else app_dir()


def logs_dir() -> Path:
    return app_dir() / "logs"


def service_logs_dir() -> Path:
    return shared_dir() / "logs"


def install_dir() -> Path:
    """%ProgramFiles%\\RemoteLink: code, venv and helper binaries. Writable only by administrators (default ACL of
    Program Files) - the LocalSystem service must never execute anything a standard user could have replaced."""
    override = os.environ.get("REMOTELINK_INSTALL")
    if override:
        return Path(override)
    return Path(os.environ.get("ProgramFiles") or "/opt") / "RemoteLink"


def bin_dir() -> Path:
    """Helper binaries (cloudflared): admin-only install dir when the service is installed, else per-user."""
    return install_dir() / "bin" if use_shared() else app_dir() / "bin"


def legacy_bin_dir() -> Path:
    return app_dir() / "bin"


def ensure_dirs() -> None:
    for d in (app_dir(), logs_dir(), bin_dir()):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:  # machine-wide dir not writable by a standard user: the installer creates it
            pass
