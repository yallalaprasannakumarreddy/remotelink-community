"""Agent-side client of the RemoteLink service: registers the desktop agent, reports lock state, relays the one-time
"remember my Windows password for remote unlock" request, and fetches network/unlock status for the settings window.
All calls are short and tolerate the service being absent (the agent then simply runs standalone)."""
from __future__ import annotations

import logging
import threading
import time

from ..control import win32
from . import ipc

log = logging.getLogger(__name__)


class ServiceClient:
    def __init__(self, name: str = ipc.BROKER_PIPE, locked_probe=win32.input_desktop_locked, interval: float = 2.0) -> None:
        self.name, self._probe, self.interval = name, locked_probe, interval
        self.connected = False
        self.last: dict = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="service-client", daemon=True)
        self._status: dict = {}
        self._status_at = 0.0
        self._lock = threading.Lock()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            ipc.call_json(self.name, {"t": "bye"}, timeout=2)
        except ipc.IpcError:
            pass

    def _loop(self) -> None:
        first = True
        while not self._stop.is_set():
            try:
                locked = self._probe()
                self.last = ipc.call_json(self.name, {"t": "hello" if first else "state", "locked": locked}, timeout=4)
                if not self.connected:
                    log.info("registered with the RemoteLink service")
                self.connected, first = True, False
            except ipc.IpcError as e:
                if self.connected:
                    log.warning("lost the RemoteLink service: %s", e)
                self.connected, first = False, True
            self._stop.wait(self.interval)

    def _call(self, obj: dict, timeout: float = 10.0) -> dict:
        try:
            return ipc.call_json(self.name, obj, timeout)
        except ipc.IpcError as e:
            return {"ok": False, "err": "service_unavailable", "msg": f"The RemoteLink service is not reachable ({e})"}

    def status(self, max_age: float = 2.0) -> dict:
        with self._lock:
            if time.monotonic() - self._status_at < max_age:
                return self._status
        res = self._call({"t": "status"}, 4)
        with self._lock:
            self._status, self._status_at = res, time.monotonic()
        return res

    def vault_status(self) -> dict:
        return self._call({"t": "vault.status"})

    def vault_set(self, user: str, domain: str, password: str) -> dict:
        return self._call({"t": "vault.set", "user": user, "domain": domain, "password": password}, 30)

    def vault_clear(self) -> dict:
        return self._call({"t": "vault.clear"})
