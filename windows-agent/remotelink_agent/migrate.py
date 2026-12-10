"""One-time, idempotent move from per-user state (%APPDATA%\\RemoteLink, DPAPI current-user) to machine-wide state
(%ProgramData%\\RemoteLink, DPAPI machine scope) so the LocalSystem service and the signed-in user's agent share ONE
identity key, ONE account database and ONE config. Run by install.ps1 as the *installing user* (only that user can decrypt
the old secrets). Safe to run repeatedly: existing machine-wide data is never overwritten."""
from __future__ import annotations

import logging
import shutil
from pathlib import Path

from . import paths
from .security.secure_store import SecureStore

log = logging.getLogger(__name__)


def migrate(user_dir: Path | None = None, shared: Path | None = None) -> list[str]:
    user_dir, shared = user_dir or paths.app_dir(), shared or paths.shared_dir()
    done: list[str] = []
    shared.mkdir(parents=True, exist_ok=True)
    (shared / "logs").mkdir(exist_ok=True)
    (shared / "bin").mkdir(exist_ok=True)

    dst_secrets = shared / "secrets.bin"
    src_secrets = user_dir / "secrets.bin"
    if src_secrets.exists():
        src = SecureStore(src_secrets, machine=False)
        data = src.export_all()
        dst = SecureStore(dst_secrets, machine=True)
        n = dst.import_all(data)  # keeps anything already present machine-wide
        if n:
            done.append(f"secrets: {n} entries moved to machine scope (identity key, account, devices, tokens)")
    elif not dst_secrets.exists():
        done.append("secrets: nothing to migrate (a new identity is created on first start)")

    src_cfg, dst_cfg = user_dir / "config.json", shared / "config.json"
    if src_cfg.exists() and not dst_cfg.exists():
        shutil.copy2(src_cfg, dst_cfg)
        done.append("config.json copied")

    for name in ("cloudflared.exe",):
        src_bin, dst_bin = user_dir / "bin" / name, shared / "bin" / name
        if src_bin.exists() and not dst_bin.exists():
            try:
                shutil.copy2(src_bin, dst_bin)
                done.append(f"{name} copied")
            except OSError as e:  # in use by a running tunnel: the installer handles that case itself
                log.info("could not copy %s: %s", name, e)

    marker = shared / "MACHINE_SCOPE"
    if not marker.exists():
        marker.write_text("machine-wide RemoteLink state; created by the installer\n", encoding="utf-8")
        done.append("machine-scope marker created")
    return done
