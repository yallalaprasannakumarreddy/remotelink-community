"""Encrypted key/value store for secrets (password hash, JWT secret, identity key, DuckDNS token ...).

Windows, per-user mode (no service installed): DPAPI current-user scope - only this Windows user can decrypt it.
Windows, machine mode (service installed): DPAPI LOCAL_MACHINE scope, file under %ProgramData%\\RemoteLink whose ACL is
limited to SYSTEM, Administrators and the installing user (set by the installer). Needed because the LocalSystem service
and the signed-in user's agent must both read the same identity/account state. See docs/SECURITY.md for the trade-off.
Other OS (development/tests only): Fernet with a key file next to the store (mode 0600).

The store may be used by two processes (service + agent): every write is a locked read-modify-write and every read
reloads the file when another process changed it.
"""
from __future__ import annotations

import contextlib
import copy
import ctypes
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from .. import paths

log = logging.getLogger(__name__)
_IS_WIN = sys.platform == "win32"

if _IS_WIN:
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _P = ctypes.POINTER
    _crypt32.CryptProtectData.argtypes = [_P(_Blob), wintypes.LPCWSTR, _P(_Blob), ctypes.c_void_p,
                                          ctypes.c_void_p, wintypes.DWORD, _P(_Blob)]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [_P(_Blob), ctypes.c_void_p, _P(_Blob), ctypes.c_void_p,
                                            ctypes.c_void_p, wintypes.DWORD, _P(_Blob)]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]

    _UI_FORBIDDEN, _LOCAL_MACHINE = 0x1, 0x4

    def _dpapi(data: bytes, protect: bool, machine: bool = False) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        inp = _Blob(len(data), ctypes.cast(buf, _P(ctypes.c_char)))
        out = _Blob()
        if protect:
            flags = _UI_FORBIDDEN | (_LOCAL_MACHINE if machine else 0)
            ok = _crypt32.CryptProtectData(ctypes.byref(inp), "RemoteLink", None, None, None, flags, ctypes.byref(out))
        else:  # the blob records its own scope; UI_FORBIDDEN so a service can never block on a prompt
            ok = _crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, _UI_FORBIDDEN, ctypes.byref(out))
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


class _FileLock:
    """Cross-process advisory lock on <store>.lock (msvcrt on Windows, flock elsewhere)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+b")
        if _IS_WIN:
            import msvcrt
            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), msvcrt.LK_LOCK, 1)  # retries for ~10 s
        else:
            import fcntl
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc) -> None:
        try:
            if _IS_WIN:
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()


class SecureStore:
    def __init__(self, path: Path | None = None, memory: bool = False, machine: bool | None = None) -> None:
        self._memory = memory
        self.machine = paths.use_shared() if machine is None else machine
        self.path = path or (paths.state_dir() / "secrets.bin")
        self._lock = threading.RLock()
        self._cache: dict[str, Any] | None = {} if memory else None
        self._sig: tuple | None = None

    # -- encryption backends ------------------------------------------------
    def _fernet(self):
        from cryptography.fernet import Fernet

        keyfile = self.path.with_suffix(".key")
        if not keyfile.exists():
            keyfile.parent.mkdir(parents=True, exist_ok=True)
            keyfile.write_bytes(Fernet.generate_key())
            try:
                os.chmod(keyfile, 0o600)
            except OSError:
                pass
        return Fernet(keyfile.read_bytes())

    def _encrypt(self, raw: bytes) -> bytes:
        return _dpapi(raw, True, self.machine) if _IS_WIN else self._fernet().encrypt(raw)

    def _decrypt(self, blob: bytes) -> bytes:
        return _dpapi(blob, False) if _IS_WIN else self._fernet().decrypt(blob)

    # -- persistence ----------------------------------------------------------
    def _file_sig(self) -> tuple | None:
        try:
            st = self.path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _load(self) -> dict[str, Any]:
        self._sig = self._file_sig()
        try:
            return json.loads(self._decrypt(self.path.read_bytes()).decode("utf-8"))
        except FileNotFoundError:
            return {}
        except Exception:
            log.exception("secrets file unreadable; starting empty (a backup is kept)")
            try:
                os.replace(self.path, self.path.with_suffix(".corrupt"))
            except OSError:
                pass
            return {}

    def _data(self) -> dict[str, Any]:
        """Cached view; reloaded when another process (service/agent) rewrote the file."""
        if self._memory:
            return self._cache  # type: ignore[return-value]
        if self._cache is None or self._file_sig() != self._sig:
            self._cache = self._load()
        return self._cache

    def _save(self) -> None:
        if self._memory:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(self._encrypt(json.dumps(self._cache).encode("utf-8")))
        os.replace(tmp, self.path)
        self._sig = self._file_sig()

    @contextlib.contextmanager
    def _writing(self):
        """Locked read-modify-write: reload what the other process may have changed, let the caller edit, save."""
        with self._lock:
            if self._memory:
                yield
                return
            with _FileLock(self.path.with_suffix(".lock")):
                self._cache = self._load()
                yield
                self._save()

    # -- API --------------------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self._data().get(key, default))

    def set(self, key: str, value: Any) -> None:
        with self._writing():
            self._data()[key] = copy.deepcopy(value)

    def delete(self, key: str) -> None:
        with self._writing():
            self._data().pop(key, None)

    def export_all(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data())

    def import_all(self, data: dict[str, Any], overwrite: bool = False) -> int:
        """Merge `data` in (used once, by the installer's per-user -> machine-wide migration). Returns keys written."""
        n = 0
        with self._writing():
            for k, v in data.items():
                if overwrite or k not in self._data():
                    self._data()[k] = copy.deepcopy(v)
                    n += 1
        return n

    def mutate(self, key: str, fn: Callable[[Any], Any], default: Any = None) -> Any:
        with self._writing():
            value = fn(copy.deepcopy(self._data().get(key, default)))
            self._data()[key] = value
            return copy.deepcopy(value)
