"""Unlock broker: the only place where an unlock request becomes a one-shot credential hand-off.

Flow (every arrow is an authenticated hop):

  phone --(E2E channel, authenticated device, confirm)--> gatekeeper --> request_unlock()   issues a TICKET (45 s, single use)
  credential provider (inside LogonUI, SYSTEM) --POLL--> broker --UNLOCK ticket-->            wakes the lock-screen tile
  credential provider --FETCH ticket--> broker --CRED--> credential provider                  once, only to LogonUI.exe as SYSTEM
  credential provider packs a KERB_INTERACTIVE_UNLOCK_LOGON and returns it to LogonUI; WINDOWS authenticates
  credential provider --RESULT ticket ntstatus--> broker                                      success or Windows' own refusal

Nothing here verifies the password itself or claims success: success is only ever "Windows reported the session unlocked"
(session-unlock notification), failure is Windows' own NTSTATUS. After a wrong-password result the stored credential is
marked invalid and NO further attempt is made until the user re-enters it (protects the account from lockout).
"""
from __future__ import annotations

import collections
import logging
import secrets
import threading
import time
from typing import Callable

from . import state as st
from .ipc import IpcError, Peer, SYSTEM_SID, json_decode, json_encode, kv_decode, kv_encode
from .vault import CredentialVault

log = logging.getLogger(__name__)

TICKET_TTL = 45.0         # a ticket is useless after this
PICKUP_DEADLINE = 20.0    # the credential provider must have fetched it by now (else it is not installed/active)
RESULT_DEADLINE = 40.0    # Windows must have answered by now after the fetch
MAX_REQUESTS, REQUEST_WINDOW = 3, 300.0
AGENT_TIMEOUT = 9.0
CP_IMAGES = ("logonui.exe",)

NT = {  # NTSTATUS / substatus -> (message, invalidates stored credential)
    0xC000006A: ("Windows rejected the stored password (wrong password). Update it in RemoteLink settings on the laptop.", True),
    0xC0000064: ("Windows does not know that user name. Update the unlock account in RemoteLink settings.", True),
    0xC0000071: ("The Windows password has expired. Sign in once at the laptop, then update it in RemoteLink settings.", True),
    0xC0000224: ("Windows requires a password change. Sign in once at the laptop, then update the stored password.", True),
    0xC0000234: ("The Windows account is locked out. Wait for the lockout to end or unlock it at the laptop.", False),
    0xC0000072: ("The Windows account is disabled.", False),
    0xC0000193: ("The Windows account has expired.", False),
    0xC000006E: ("Windows refused this sign-in (account restriction / sign-in hours).", False),
    0xC000015B: ("This account is not allowed to sign in interactively on this PC.", False),
    0xC000006D: ("Windows rejected the sign-in.", False),
}


class BrokerError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code, self.message = code, message or code


class _Ticket:
    __slots__ = ("id", "created", "fetched_at", "done")

    def __init__(self, now: float) -> None:
        self.id = secrets.token_urlsafe(24)
        self.created = now  # from the broker's clock, so every deadline uses one time base
        self.fetched_at: float | None = None
        self.done = False


class UnlockBroker:
    def __init__(self, state: st.HostState, vault: CredentialVault, allow_unlock: Callable[[], bool] = lambda: True,
                 validator: Callable[[str, str, str], tuple[bool, str]] | None = None,
                 status_provider: Callable[[], dict] | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.state, self.vault, self._allow, self._validate = state, vault, allow_unlock, validator or default_validator
        self._status_provider = status_provider or (lambda: {})
        self._clock = clock
        self._cv = threading.Condition()
        self._ticket: _Ticket | None = None
        self._requests: collections.deque[float] = collections.deque()
        self._agent_seen = 0.0
        self.cp_last_seen = 0.0
        self.refresh_flags()

    # ---- helpers ------------------------------------------------------------------------------------------------
    def refresh_flags(self) -> None:
        self.state.set_vault(self.vault.ready(), self._allow())

    def _live(self) -> _Ticket | None:
        t = self._ticket
        if t and not t.done and self._clock() - t.created < TICKET_TTL:
            return t
        return None

    # ---- phone side --------------------------------------------------------------------------------------------------
    def request_unlock(self, actor: str) -> dict:
        with self._cv:
            if not self._allow():
                raise BrokerError("unlock_disabled", "Remote unlock is turned off in the laptop settings")
            snap = self.state.snapshot()
            if snap["state"] == st.UNLOCKING and self._live():
                return {"status": "already_in_progress"}
            if snap["state"] not in st.UNLOCKABLE:
                raise BrokerError("not_locked", f"The laptop is not locked (state: {snap['state']})")
            if not self.vault.ready():
                s = self.vault.status()
                raise BrokerError("unlock_not_configured" if not s["configured"] else "unlock_credential_invalid",
                                  "Remote unlock is not set up. Enter the Windows password once in RemoteLink settings on the laptop."
                                  if not s["configured"] else
                                  f"The stored Windows password was rejected earlier ({s['last_error'] or 'invalid'}). Update it in RemoteLink settings on the laptop.")
            now = self._clock()
            while self._requests and now - self._requests[0] > REQUEST_WINDOW:
                self._requests.popleft()
            if len(self._requests) >= MAX_REQUESTS:
                raise BrokerError("rate_limited", "Too many unlock attempts. Wait a few minutes (this protects your Windows account from lockout).")
            self._requests.append(now)
            self._ticket = _Ticket(now)
            log.warning("AUDIT unlock requested by %s (ticket %s...)", actor, self._ticket.id[:6])
            self.state.unlock_begin()
            self._cv.notify_all()
        return {"status": "requested", "account": self.vault.status()["account"]}

    def tick(self) -> None:
        """Called about once a second by the host: deadlines and agent liveness."""
        with self._cv:
            t, now = self._ticket, self._clock()
            if t and not t.done:
                if t.fetched_at is None and now - t.created > PICKUP_DEADLINE:
                    t.done = True
                    log.warning("unlock ticket was not picked up: the credential provider is not active")
                    self.state.unlock_failed("Windows did not pick up the request. The RemoteLink credential provider may not be installed "
                                             "(re-run install.ps1 as administrator and restart the laptop once).")
                elif t.fetched_at is not None and now - t.fetched_at > RESULT_DEADLINE:
                    t.done = True
                    self.state.unlock_failed("Windows did not report a result. Check the laptop screen.")
        if self._agent_seen and time.time() - self._agent_seen > AGENT_TIMEOUT:
            self._agent_seen = 0.0
            self.state.set_agent(False)

    # ---- credential provider side (KV frames) ------------------------------------------------------------------------
    def handle_credprov(self, peer: Peer, payload: bytes) -> bytes:
        try:
            verb, f = kv_decode(payload)
        except IpcError:
            return kv_encode("ERR", {"code": "bad_frame"})
        self.cp_last_seen = time.time()
        if verb == "POLL":
            return self._cp_poll(float(min(max(float(f.get("wait", "0") or 0), 0), 25)))
        if verb == "FETCH":
            return self._cp_fetch(f.get("ticket", ""))
        if verb == "RESULT":
            return self._cp_result(f.get("ticket", ""), _hex(f.get("status")), _hex(f.get("substatus")))
        return kv_encode("ERR", {"code": "unknown_verb"})

    def _cp_poll(self, wait: float) -> bytes:
        deadline = self._clock() + wait
        with self._cv:
            while True:
                t = self._live()
                if t and t.fetched_at is None:
                    return kv_encode("UNLOCK", {"ticket": t.id})
                left = deadline - self._clock()
                if left <= 0:
                    return kv_encode("IDLE")
                self._cv.wait(min(left, 1.0))

    def _cp_fetch(self, ticket: str) -> bytes:
        with self._cv:
            t = self._live()
            if not t or t.fetched_at is not None or not ticket or not secrets.compare_digest(t.id, ticket):
                return kv_encode("ERR", {"code": "no_ticket"})
            cred = self.vault.get()
            if cred is None:
                t.done = True
                self.state.unlock_failed("No Windows credential is stored.")
                return kv_encode("ERR", {"code": "no_credential"})
            t.fetched_at = self._clock()  # single use: a second FETCH is refused
        self.state.unlock_verifying()
        log.info("credential handed to the credential provider for this ticket")
        return kv_encode("CRED", {"user": cred.user, "domain": cred.domain, "password": cred.password})

    def _cp_result(self, ticket: str, status: int, substatus: int) -> bytes:
        with self._cv:
            t = self._ticket
            if not t or not ticket or not secrets.compare_digest(t.id, ticket):
                return kv_encode("OK")
            t.done = True
        if status == 0:
            log.warning("AUDIT Windows accepted the unlock")

            # Some Windows configurations do not deliver the WTS unlock
            # notification to the service reliably. Confirm the actual
            # session state directly before finishing the unlock flow.
            try:
                from . import wts
                has_user, locked = wts.probe_initial()

                if has_user and locked is False:
                    self.state.on_session_event("unlock")
                else:
                    self.state.unlock_cancel()
            except Exception:
                self.state.unlock_cancel()
        else:
            code = substatus or status
            msg, invalid = NT.get(code) or NT.get(status) or (f"Windows refused the unlock (0x{status:08X}/0x{substatus:08X}).", False)
            log.warning("AUDIT Windows refused the unlock: 0x%08X/0x%08X", status, substatus)
            if invalid:
                self.vault.mark_invalid(f"0x{code:08X}")
            self.state.unlock_failed(msg)
        self.refresh_flags()
        return kv_encode("OK")

    # ---- agent side (JSON frames) -----------------------------------------------------------------------------------------
    def handle_agent(self, peer: Peer, payload: bytes) -> bytes:
        try:
            m = json_decode(payload)
            t = m.get("t")
            if t in ("hello", "state"):
                self._agent_seen = time.time()
                self.state.set_agent(True, locked=m.get("locked") if isinstance(m.get("locked"), bool) else None)
                return json_encode({"ok": True, "state": self.state.snapshot()})
            if t == "bye":
                self._agent_seen = 0.0
                self.state.set_agent(False)
                return json_encode({"ok": True})
            if t == "status":
                return json_encode({"ok": True, "state": self.state.snapshot(), "unlock": self.vault.status(), **self._status_provider()})
            if t == "vault.status":
                return json_encode({"ok": True, **self.vault.status()})
            if t == "vault.set":
                ok, msg = self._validate(str(m.get("user", "")), str(m.get("domain", "")), str(m.get("password", "")))
                if not ok:
                    return json_encode({"ok": False, "err": "windows_rejected", "msg": msg})
                self.vault.set(str(m["user"]), str(m.get("domain", "")), str(m["password"]))
                self.refresh_flags()
                return json_encode({"ok": True, **self.vault.status()})
            if t == "vault.clear":
                self.vault.clear()
                self.refresh_flags()
                return json_encode({"ok": True})
            return json_encode({"ok": False, "err": "unknown_type"})
        except (ValueError, KeyError, IpcError) as e:
            return json_encode({"ok": False, "err": "bad_request", "msg": str(e)})


def _hex(v: str | None) -> int:
    try:
        return int(v or "0", 16) & 0xFFFFFFFF
    except ValueError:
        return 0xFFFFFFFF


def default_validator(user: str, domain: str, password: str) -> tuple[bool, str]:
    """Windows: ask Windows (LogonUserW) whether this account/password pair is real - once, when it is stored - so a typo
    is caught immediately instead of at the lock screen. Other OS: accepts (development only)."""
    import sys
    if sys.platform != "win32":
        return True, "development: not verified"
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.LogonUserW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    h = wintypes.HANDLE()
    LOGON32_LOGON_INTERACTIVE, LOGON32_PROVIDER_DEFAULT = 2, 0
    if adv.LogonUserW(user, domain or ".", password, LOGON32_LOGON_INTERACTIVE, LOGON32_PROVIDER_DEFAULT, ctypes.byref(h)):
        ctypes.WinDLL("kernel32").CloseHandle(h)
        return True, ""
    err = ctypes.get_last_error()
    return False, {1326: "Wrong user name or password.", 1331: "That account is disabled.", 1909: "That account is locked out.",
                   1330: "That password has expired.", 1327: "Account restriction (blank passwords are not allowed for sign-in)."}.get(
        err, f"Windows rejected the credentials (error {err}).")
