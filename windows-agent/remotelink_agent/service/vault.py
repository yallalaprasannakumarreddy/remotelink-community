"""Where the Windows account credential used for remote unlock is kept.

Windows: an LSA private-data secret (`L$RemoteLinkUnlock`) - the same protected store Windows itself uses for service and
auto-logon passwords. Only SYSTEM (the RemoteLink service) can read it; neither the phone, the user agent, nor other local
users can. The credential is never returned over any pipe except to the credential provider while an unlock ticket is
live (broker.py), and never logged.

Other OS (development/tests): a Fernet-encrypted file - NOT a security boundary, only there so the logic is testable.

It is deliberately separate from the RemoteLink account: the RemoteLink login (phone password) is never used as the
Windows password. The user types the Windows password once, locally, in the laptop's RemoteLink settings window.
"""
from __future__ import annotations

import ctypes
import json
import logging
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .. import paths

log = logging.getLogger(__name__)
IS_WIN = sys.platform == "win32"
SECRET_NAME = "L$RemoteLinkUnlock"


@dataclass(frozen=True)
class Credential:
    user: str
    domain: str
    password: str


# ------------------------------------------------------------------------------------------------ backends
class FileBackend:
    """Development/test backend only."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _fernet(self):
        from cryptography.fernet import Fernet
        k = self.path.with_suffix(".key")
        if not k.exists():
            k.parent.mkdir(parents=True, exist_ok=True)
            k.write_bytes(Fernet.generate_key())
        return Fernet(k.read_bytes())

    def store(self, text: str | None) -> None:
        if text is None:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(self._fernet().encrypt(text.encode("utf-8")))

    def load(self) -> str | None:
        try:
            return self._fernet().decrypt(self.path.read_bytes()).decode("utf-8")
        except FileNotFoundError:
            return None


class LsaBackend:  # pragma: no cover - Windows only
    POLICY_GET_PRIVATE_INFORMATION, POLICY_CREATE_SECRET = 0x4, 0x20
    STATUS_OBJECT_NAME_NOT_FOUND = 0xC0000034

    def __init__(self) -> None:
        from ctypes import wintypes
        self.w = wintypes

        class US(ctypes.Structure):
            _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

        class OA(ctypes.Structure):
            _fields_ = [("Length", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE), ("ObjectName", ctypes.c_void_p),
                        ("Attributes", wintypes.ULONG), ("SecurityDescriptor", ctypes.c_void_p),
                        ("SecurityQualityOfService", ctypes.c_void_p)]
        self.US, self.OA = US, OA
        self.adv = ctypes.WinDLL("advapi32", use_last_error=True)
        self.adv.LsaOpenPolicy.argtypes = [ctypes.c_void_p, ctypes.POINTER(OA), wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        self.adv.LsaStorePrivateData.argtypes = [wintypes.HANDLE, ctypes.POINTER(US), ctypes.c_void_p]
        self.adv.LsaRetrievePrivateData.argtypes = [wintypes.HANDLE, ctypes.POINTER(US), ctypes.POINTER(ctypes.POINTER(US))]
        self.adv.LsaFreeMemory.argtypes = [ctypes.c_void_p]
        self.adv.LsaClose.argtypes = [wintypes.HANDLE]
        for fn in (self.adv.LsaOpenPolicy, self.adv.LsaStorePrivateData, self.adv.LsaRetrievePrivateData):
            fn.restype = wintypes.ULONG
        self.adv.LsaNtStatusToWinError.argtypes = [wintypes.ULONG]
        self.adv.LsaNtStatusToWinError.restype = wintypes.ULONG

    def _us(self, s: str):
        b = ctypes.create_unicode_buffer(s)
        return self.US(len(s) * 2, len(s) * 2 + 2, ctypes.cast(b, ctypes.c_void_p)), b

    def _policy(self):
        attrs = self.OA()
        attrs.Length = ctypes.sizeof(self.OA)
        h = self.w.HANDLE()
        st = self.adv.LsaOpenPolicy(None, ctypes.byref(attrs), self.POLICY_GET_PRIVATE_INFORMATION | self.POLICY_CREATE_SECRET, ctypes.byref(h))
        if st:
            raise OSError(f"LsaOpenPolicy failed (0x{st:08X}, win32 {self.adv.LsaNtStatusToWinError(st)}) - run as the service/SYSTEM or administrator")
        return h

    def store(self, text: str | None) -> None:
        h = self._policy()
        try:
            key, _kb = self._us(SECRET_NAME)
            if text is None:
                st = self.adv.LsaStorePrivateData(h, ctypes.byref(key), None)
            else:
                val, _vb = self._us(text)
                st = self.adv.LsaStorePrivateData(h, ctypes.byref(key), ctypes.byref(val))
            if st and st != self.STATUS_OBJECT_NAME_NOT_FOUND:
                raise OSError(f"LsaStorePrivateData failed (0x{st:08X})")
        finally:
            self.adv.LsaClose(h)

    def load(self) -> str | None:
        h = self._policy()
        try:
            key, _kb = self._us(SECRET_NAME)
            out = ctypes.POINTER(self.US)()
            st = self.adv.LsaRetrievePrivateData(h, ctypes.byref(key), ctypes.byref(out))
            if st == self.STATUS_OBJECT_NAME_NOT_FOUND:
                return None
            if st:
                raise OSError(f"LsaRetrievePrivateData failed (0x{st:08X})")
            try:
                return ctypes.wstring_at(ctypes.cast(out.contents.Buffer, ctypes.c_void_p), out.contents.Length // 2)
            finally:
                self.adv.LsaFreeMemory(out)
        finally:
            self.adv.LsaClose(h)


# ------------------------------------------------------------------------------------------------ vault
class CredentialVault:
    """Secret in the backend; non-secret status (who, valid?, when) in unlock.json next to the other shared state."""

    def __init__(self, backend=None, meta_path: Path | None = None) -> None:
        # Non-secret status lives in the SYSTEM profile's AppData (readable only by SYSTEM/Administrators), not in the
        # user-writable shared folder: a standard user cannot flip "valid" or point the account elsewhere.
        self.backend = backend or (LsaBackend() if IS_WIN else FileBackend(paths.shared_dir() / "unlock-dev.bin"))
        self.meta_path = meta_path or ((paths.app_dir() if IS_WIN else paths.shared_dir()) / "unlock.json")
        self._lock = threading.RLock()

    def _meta(self) -> dict:
        try:
            return json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}

    def _save_meta(self, m: dict) -> None:
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(m), encoding="utf-8")
        tmp.replace(self.meta_path)

    def set(self, user: str, domain: str, password: str) -> None:
        user, domain = user.strip(), domain.strip()
        if not user or not password or len(password) > 512 or len(user) > 256 or len(domain) > 256:
            raise ValueError("user and password are required (password up to 512 characters)")
        if any(c in user + domain for c in "\r\n\0"):
            raise ValueError("invalid characters in user name")
        with self._lock:
            self.backend.store(json.dumps({"user": user, "domain": domain, "password": password}))
            self._save_meta({"user": user, "domain": domain, "valid": True, "set_at": time.time(), "last_error": ""})
        log.info("remote-unlock credential stored for %s\\%s", domain or ".", user)

    def clear(self) -> None:
        with self._lock:
            self.backend.store(None)
            self._save_meta({})
        log.info("remote-unlock credential removed")

    def get(self) -> Credential | None:
        """Only the broker, and only while serving a live ticket to the credential provider, calls this."""
        with self._lock:
            raw = self.backend.load()
            if not raw:
                return None
            d = json.loads(raw)
            return Credential(d["user"], d.get("domain", ""), d["password"])

    def mark_invalid(self, reason: str) -> None:
        """After Windows rejected the stored password we STOP trying: repeated wrong attempts would lock the account."""
        with self._lock:
            m = self._meta()
            m.update(valid=False, last_error=reason)
            self._save_meta(m)

    def status(self) -> dict:
        m = self._meta()
        configured = bool(m.get("user"))
        return {"configured": configured, "valid": bool(m.get("valid")) if configured else False,
                "account": (f"{m['domain']}\\{m['user']}" if m.get("domain") else m.get("user", "")) if configured else "",
                "last_error": m.get("last_error", ""), "set_at": m.get("set_at", 0)}

    def ready(self) -> bool:
        s = self.status()
        return s["configured"] and s["valid"]
