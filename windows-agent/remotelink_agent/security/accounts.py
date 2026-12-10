"""Single-account auth service: username+password login, device enrolment, rotating refresh tokens."""
from __future__ import annotations

import hmac
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .passwords import hash_password, validate_new_password, verify_password
from .ratelimit import LoginLimiter
from .secure_store import SecureStore
from .tokens import TokenService

log = logging.getLogger(__name__)
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
REFRESH_GRACE = 120.0  # seconds a just-rotated token is still accepted (lost response / retry)


class AuthError(Exception):
    def __init__(self, code: str, message: str = "", retry_after: float = 0.0) -> None:
        super().__init__(code)
        self.code, self.message, self.retry_after = code, message or code, retry_after


@dataclass
class AuthResult:
    device_id: str
    device_name: str
    session_id: str
    access: str
    access_exp: float
    refresh: str
    refresh_exp: float


def _b(s: str) -> bytes:
    return s.strip().lower().encode("utf-8")


class AuthService:
    def __init__(self, store: SecureStore, tokens: TokenService,
                 refresh_ttl_days: Callable[[], int] = lambda: 30) -> None:
        self.store, self.tokens, self._ttl_days = store, tokens, refresh_ttl_days
        self._lock = threading.RLock()
        self._ip_limiter = LoginLimiter(threshold=4)
        self._global_limiter = LoginLimiter(threshold=15)
        self._dummy: str | None = None

    # -- state ------------------------------------------------------------------
    def _state(self) -> dict:
        s = self.store.get("auth") or {}
        s.setdefault("account", None)
        s.setdefault("devices", {})
        s.setdefault("pairing_until", 0)
        return s

    def _save(self, s: dict) -> None:
        self.store.set("auth", s)

    def has_account(self) -> bool:
        return bool(self._state()["account"])

    def username(self) -> str:
        acc = self._state()["account"]
        return acc["username"] if acc else ""

    # -- account management -------------------------------------------------------
    def create_account(self, username: str, password: str) -> None:
        if not USERNAME_RE.match(username or ""):
            raise ValueError("Username: 3-32 characters (letters, digits, . _ -)")
        validate_new_password(password, username)
        with self._lock:
            st = self._state()
            if st["account"]:
                raise ValueError("An account already exists")
            st["account"] = {"username": username.strip(), "pw_hash": hash_password(password)}
            self._save(st)
        log.info("account created for %s", username)

    def change_password(self, new_password: str, old_password: str | None = None) -> None:
        with self._lock:
            st = self._state()
            acc = st["account"]
            if not acc:
                raise ValueError("No account")
            if old_password is not None and not verify_password(old_password, acc["pw_hash"]):
                raise ValueError("Current password is wrong")
            validate_new_password(new_password, acc["username"])
            acc["pw_hash"] = hash_password(new_password)
            st["devices"] = {}  # every phone must sign in again
            self._save(st)
        log.info("password changed; all devices signed out")

    # -- device management ----------------------------------------------------------
    def open_pairing(self, seconds: int = 600) -> float:
        with self._lock:
            st = self._state()
            st["pairing_until"] = time.time() + seconds
            self._save(st)
            return st["pairing_until"]

    def pairing_open(self) -> bool:
        return time.time() < self._state().get("pairing_until", 0)

    def devices(self) -> list[dict]:
        return [
            {"id": k, "name": v.get("name", ""), "model": v.get("model", ""),
             "created": v.get("created", 0), "last_seen": v.get("last_seen", 0)}
            for k, v in self._state()["devices"].items()
        ]

    def revoke(self, device_id: str) -> bool:
        with self._lock:
            st = self._state()
            gone = st["devices"].pop(device_id, None) is not None
            self._save(st)
            return gone

    def device_valid(self, device_id: str) -> bool:
        return device_id in self._state()["devices"]

    # -- login -------------------------------------------------------------------------
    @staticmethod
    def _device(device: dict) -> dict:
        did = (device or {}).get("id", "")
        if not isinstance(did, str) or not DEVICE_ID_RE.match(did):
            raise AuthError("bad_device", "Invalid device id")
        return {"id": did, "name": str(device.get("name", "Phone"))[:64], "model": str(device.get("model", ""))[:64]}

    def _dummy_hash(self) -> str:
        if self._dummy is None:
            self._dummy = hash_password("not-a-real-password")
        return self._dummy

    def login(self, username: str, password: str, device: dict, ip: str) -> AuthResult:
        wait = max(self._ip_limiter.check(ip), self._global_limiter.check("*"))
        if wait > 0:
            raise AuthError("rate_limited", "Too many attempts. Try again later.", wait)
        dev = self._device(device)
        acc = self._state()["account"]
        if not acc:
            raise AuthError("no_account", "No account exists yet. Create it in the RemoteLink window on the laptop.")
        user_ok = isinstance(username, str) and hmac.compare_digest(_b(username), _b(acc["username"]))
        # always run bcrypt so timing does not reveal whether the username exists
        pw_ok = verify_password(password if isinstance(password, str) else "",
                                acc["pw_hash"] if user_ok else self._dummy_hash())
        if not (user_ok and pw_ok):
            self._ip_limiter.fail(ip)
            self._global_limiter.fail("*")
            log.warning("failed login from %s", ip)
            raise AuthError("bad_credentials", "Wrong username or password")
        self._ip_limiter.success(ip)
        with self._lock:
            st = self._state()
            devices, now = st["devices"], time.time()
            if dev["id"] not in devices:
                if devices and now > st.get("pairing_until", 0):
                    raise AuthError("device_not_approved",
                                    "A different phone is already paired. Use 'Pair new phone' on the laptop first.")
                devices.clear()  # exactly one phone is supported; a newly paired phone replaces the old one
                devices[dev["id"]] = {"created": now}
                st["pairing_until"] = 0
                log.info("enrolled device %s (%s)", dev["name"], dev["id"][:8])
            return self._issue(st, dev, rotate_from=None)

    def refresh(self, refresh_token: str, device_id: str, ip: str) -> AuthResult:
        key = "r:" + ip
        wait = self._ip_limiter.check(key)
        if wait > 0:
            raise AuthError("rate_limited", "Too many attempts", wait)
        with self._lock:
            st = self._state()
            d = st["devices"].get(device_id) if isinstance(device_id, str) else None
            if not d or not isinstance(refresh_token, str):
                self._ip_limiter.fail(key)
                raise AuthError("invalid_refresh", "Please sign in again")
            h, now = TokenService.hash_refresh(refresh_token), time.time()
            cur, prev = d.get("refresh_hash"), d.get("prev_hash")
            ok_cur = bool(cur) and hmac.compare_digest(h, cur) and (self._ttl_days() == 0 or now < d.get("refresh_exp", 0))
            ok_prev = bool(prev) and hmac.compare_digest(h, prev) and now - d.get("rotated_at", 0) < REFRESH_GRACE
            if not (ok_cur or ok_prev):
                self._ip_limiter.fail(key)
                if prev and hmac.compare_digest(h, prev):  # old token replayed after the grace period: treat as theft
                    st["devices"].pop(device_id, None)
                    self._save(st)
                    log.warning("refresh token reuse detected; device %s revoked", device_id[:8])
                raise AuthError("invalid_refresh", "Please sign in again")
            self._ip_limiter.success(key)
            dev = {"id": device_id, "name": d.get("name", "Phone"), "model": d.get("model", "")}
            if self._ttl_days() == 0 and ok_cur:
                # Durable pairing: retain the Keystore-protected credential until revocation.
                # Refreshing access is idempotent even if a response is lost for days.
                sid = secrets.token_hex(8)
                access, aexp = self.tokens.issue_access(device_id, sid)
                def touch(current):
                    paired = (current or {}).get("devices", {}).get(device_id)
                    if not paired or not hmac.compare_digest(paired.get("refresh_hash") or "", h):
                        raise AuthError("invalid_refresh", "Please sign in again")
                    paired.update(last_seen=now, refresh_exp=0)
                    return current
                self.store.mutate("auth", touch)
                return AuthResult(device_id, dev["name"], sid, access, aexp, refresh_token, 0)
            return self._issue(st, dev, rotate_from=cur)

    def _issue(self, st: dict, dev: dict, rotate_from: str | None) -> AuthResult:
        refresh, rhash = self.tokens.new_refresh()
        now = time.time()
        rexp = 0 if self._ttl_days() == 0 else now + self._ttl_days() * 86400
        sid = secrets.token_hex(8)
        access, aexp = self.tokens.issue_access(dev["id"], sid)
        d = st["devices"][dev["id"]]
        d.update(name=dev["name"], model=dev["model"], last_seen=now, refresh_hash=rhash,
                 refresh_exp=rexp, prev_hash=rotate_from, rotated_at=now)
        self._save(st)
        return AuthResult(dev["id"], dev["name"], sid, access, aexp, refresh, rexp)
