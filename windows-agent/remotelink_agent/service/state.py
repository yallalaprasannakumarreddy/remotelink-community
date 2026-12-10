"""Host state machine: what can the phone actually do with the laptop right now?

States (what the phone shows):
  ready          interactive desktop is unlocked and the user agent is serving -> full control
  locked         a user session exists but is locked                          -> "UNLOCK LAPTOP"
  signed_out     sign-in screen, no user session (after a reboot / sign-out)   -> "UNLOCK LAPTOP" (signs in)
  unlocking      an unlock ticket was issued; Windows is authenticating
  unlock_failed  Windows (or the credential provider) refused; see `detail`
  starting       unlocked but the RemoteLink user agent is not running yet
  sleeping       the PC announced sleep/hibernate (the link drops right after)
  shutting_down / restarting   announced by the PC

Inputs come from three places: Windows session/power notifications (the service), the user agent (it can observe the
input desktop directly and registers/unregisters itself), and the unlock broker. All thread-safe; `wait()` supports
long-polling from IPC threads.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

READY, LOCKED, SIGNED_OUT, UNLOCKING, UNLOCK_FAILED, STARTING = "ready", "locked", "signed_out", "unlocking", "unlock_failed", "starting"
SLEEPING, SHUTTING_DOWN, RESTARTING = "sleeping", "shutting_down", "restarting"
UNLOCKABLE = (LOCKED, SIGNED_OUT, UNLOCK_FAILED)


@dataclass
class _Inputs:
    has_user_session: bool = True
    session_locked: bool = False          # from WTS lock/unlock notifications
    agent_online: bool = False
    agent_locked: bool | None = None      # from the agent's own input-desktop probe (authoritative when present)
    power: str = "on"                     # on | suspending | shutting_down | restarting
    unlock_phase: str = "idle"            # idle | waiting | verifying | failed
    unlock_msg: str = ""
    vault_ready: bool = False
    unlock_allowed: bool = True


class HostState:
    def __init__(self) -> None:
        self._i = _Inputs()
        self._cv = threading.Condition()
        self.seq = 0
        self.since = time.time()
        self._last = self._derive()
        self._listeners: list = []

    # ---- derivation ---------------------------------------------------------------------------------------------
    def _locked(self) -> bool:
        i = self._i
        return i.agent_locked if (i.agent_online and i.agent_locked is not None) else i.session_locked

    def _derive(self) -> str:
        i = self._i
        if i.power in (SHUTTING_DOWN, RESTARTING):
            return i.power
        if i.power == "suspending":
            return SLEEPING
        if i.unlock_phase in ("waiting", "verifying"):
            return UNLOCKING
        if not i.has_user_session:
            return UNLOCK_FAILED if i.unlock_phase == "failed" else SIGNED_OUT
        if self._locked():
            return UNLOCK_FAILED if i.unlock_phase == "failed" else LOCKED
        return READY if i.agent_online else STARTING

    def snapshot(self) -> dict:
        with self._cv:
            st, i = self._last, self._i
            return {"state": st, "detail": i.unlock_msg if st == UNLOCK_FAILED else "", "since": self.since, "seq": self.seq,
                    "can_unlock": bool(i.vault_ready and i.unlock_allowed and st in UNLOCKABLE),
                    "can_control": st == READY, "agent_online": i.agent_online, "unlock_configured": i.vault_ready}

    # ---- mutation ---------------------------------------------------------------------------------------------------
    def _apply(self, **changes) -> bool:
        with self._cv:
            before = (self._last, self._i.unlock_msg, self._i.vault_ready, self._i.unlock_allowed, self._i.agent_online)
            for k, v in changes.items():
                setattr(self._i, k, v)
            st = self._derive()
            if st == READY or st in (LOCKED, SIGNED_OUT):  # a settled state forgets an old failure
                if self._i.unlock_phase == "failed" and st != UNLOCK_FAILED:
                    self._i.unlock_phase, self._i.unlock_msg = "idle", ""
            if st != self._last:
                self._last, self.since = st, time.time()
            after = (self._last, self._i.unlock_msg, self._i.vault_ready, self._i.unlock_allowed, self._i.agent_online)
            changed = after != before
            if changed:
                self.seq += 1
                self._cv.notify_all()
                listeners = list(self._listeners)
        if changed:
            snap = self.snapshot()
            for fn in listeners:
                try:
                    fn(snap)
                except Exception:
                    pass
        return changed

    def add_listener(self, fn) -> None:
        self._listeners.append(fn)

    def wait(self, seq: int, timeout: float) -> dict:
        """Long-poll: returns as soon as the state sequence differs from `seq` (or after `timeout`)."""
        with self._cv:
            self._cv.wait_for(lambda: self.seq != seq, timeout)
        return self.snapshot()

    # ---- events -------------------------------------------------------------------------------------------------------
    def on_session_event(self, event: str) -> None:
        """event: logon | logoff | lock | unlock | console_connect | console_disconnect | remote_connect | remote_disconnect"""
        # A Windows notification is the newest information we have, so it supersedes the agent's last (up to 2 s old) probe;
        # the agent's next report then confirms or corrects it.
        if event == "lock":
            self._apply(has_user_session=True, session_locked=True, agent_locked=None)
        elif event == "unlock":
            self._apply(has_user_session=True, session_locked=False, agent_locked=None, unlock_phase="idle", unlock_msg="")
        elif event == "logon":
            self._apply(has_user_session=True, session_locked=False, unlock_phase="idle", unlock_msg="", agent_locked=None)
        elif event == "logoff":
            self._apply(has_user_session=False, session_locked=False, agent_online=False, agent_locked=None)
        elif event == "console_disconnect":  # fast-user-switch / RDP takeover shows the sign-in screen
            self._apply(session_locked=True, agent_locked=None)

    def on_power_event(self, event: str) -> None:
        """event: suspend | resume | shutdown | restart"""
        if event == "suspend":
            self._apply(power="suspending")
        elif event == "resume":
            # after resume Windows normally shows the lock screen; the next lock event/agent probe confirms
            self._apply(power="on", agent_locked=None)
        elif event == "shutdown":
            self._apply(power=SHUTTING_DOWN if self._i.power != RESTARTING else RESTARTING)
        elif event == "restart":
            self._apply(power=RESTARTING)

    def set_agent(self, online: bool, locked: bool | None = None) -> None:
        self._apply(agent_online=online, agent_locked=locked if online else None, has_user_session=True if online else self._i.has_user_session)

    def set_vault(self, ready: bool, allowed: bool = True) -> None:
        self._apply(vault_ready=ready, unlock_allowed=allowed)

    def unlock_begin(self) -> None:
        self._apply(unlock_phase="waiting", unlock_msg="")

    def unlock_verifying(self) -> None:
        self._apply(unlock_phase="verifying")

    def unlock_failed(self, message: str) -> None:
        self._apply(unlock_phase="failed", unlock_msg=message)

    def unlock_cancel(self) -> None:
        self._apply(unlock_phase="idle", unlock_msg="")

    @property
    def phase(self) -> str:
        return self._i.unlock_phase

    @property
    def state(self) -> str:
        return self._last
