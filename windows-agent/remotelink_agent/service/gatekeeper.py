"""Gatekeeper: the phone-facing endpoint the SERVICE runs while the desktop agent cannot serve (laptop locked, at the
sign-in screen, agent not started yet).

It speaks the normal RemoteLink protocol - same signed ECDH handshake, same account/device authentication, same
refresh-token rotation (it shares the account store with the agent) - but offers only what makes sense without a desktop:
  host.info / host.state     what state is the laptop in (the phone renders LOCKED / SIGNING IN / STARTING ...)
  unlock.request             ask Windows for a real unlock through the credential provider (broker.py)
  sys.sleep|hibernate|restart|shutdown|power.cancel   power actions (confirm required, same permission switch)
Everything else is answered with `host_not_ready` + the current state. When the desktop becomes ready the front door drops
these sessions and the phone reconnects to the agent by itself.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys

from ..config import ConfigStore
from ..control import ActionError, telemetry, wake
from ..network import netinfo
from ..security.accounts import AuthService
from ..security.identity import Identity
from ..server.public import make_public_app
from . import state as st
from .broker import BrokerError, UnlockBroker

log = logging.getLogger(__name__)
WOL_PORT = 9
POWER = {"sleep", "hibernate", "restart", "shutdown"}


class ServicePower:
    """Power actions executed by the service (SYSTEM). Injectable for tests."""

    def run(self, action: str) -> None:
        if sys.platform != "win32":
            raise ActionError("unsupported", "power actions need Windows")
        flags = 0x08000000
        if action == "restart":
            subprocess.run(["shutdown", "/r", "/t", "10", "/c", "RemoteLink: restart requested from phone"], creationflags=flags)
        elif action == "shutdown":
            subprocess.run(["shutdown", "/s", "/t", "10", "/c", "RemoteLink: shutdown requested from phone"], creationflags=flags)
        elif action in ("sleep", "hibernate"):
            import ctypes
            ctypes.WinDLL("powrprof").SetSuspendState(action == "hibernate", False, False)

    def cancel(self) -> None:
        if sys.platform == "win32":
            subprocess.run(["shutdown", "/a"], creationflags=0x08000000)


class _NoInput:
    def release_all(self) -> None:
        pass


class GatekeeperDispatcher:
    def __init__(self, gk: "Gatekeeper") -> None:
        self.gk = gk

    async def handle(self, s, m: dict) -> None:
        t = m.get("t")
        if not isinstance(t, str) or len(t) > 40:
            return
        rid = m.get("id")
        if t == "ping":
            await s.send({"t": "pong", "ts": m.get("ts")})
            return
        if t == "res":
            return s.resolve(m)
        if t == "auth.refresh":
            return await s.renew(m)
        if t.startswith("ph."):
            return
        gk, snap = self.gk, self.gk.state.snapshot()
        if t in ("host.info", "sys.info"):
            return await s.respond(rid, True, {"host": gk.host_info()})
        if t == "host.state":
            return await s.respond(rid, True, snap)
        if t == "unlock.status":
            return await s.respond(rid, True, {**snap, "vault": gk.broker.vault.status()})
        if t == "unlock.request":
            return await self._unlock(s, rid, m)
        if t in ("sys.sleep", "sys.hibernate", "sys.restart", "sys.shutdown"):
            return await self._power(s, rid, m, t.split(".", 1)[1])
        if t == "sys.power.cancel":
            if not gk.cfg.get().allow_power:
                return await s.respond(rid, False, err="disabled_on_laptop", message="'allow_power' is turned off in the laptop settings")
            await asyncio.get_running_loop().run_in_executor(None, gk.power.cancel)
            return await s.respond(rid, True)
        if t == "host.status":
            return await s.respond(rid, True, telemetry.snapshot())
        if t == "sys.wake.diag":
            return await s.respond(rid, True, await asyncio.get_running_loop().run_in_executor(None, wake.diagnose))
        await s.respond(rid, False, {"state": snap["state"]}, err="host_not_ready",
                        message=f"The laptop is {snap['state'].replace('_', ' ')}; this action needs an unlocked desktop")

    async def handle_binary(self, s, payload: bytes) -> None:
        return None

    async def _unlock(self, s, rid, m: dict) -> None:
        if m.get("confirm") is not True:
            return await s.respond(rid, False, err="confirm_required", message="Unlock must be confirmed on the phone")
        try:
            data = await asyncio.get_running_loop().run_in_executor(None, self.gk.broker.request_unlock, s.device_name or "phone")
            await s.respond(rid, True, {**data, **self.gk.state.snapshot()})
        except BrokerError as e:
            await s.respond(rid, False, self.gk.state.snapshot(), err=e.code, message=e.message)

    async def _power(self, s, rid, m: dict, action: str) -> None:
        cfg = self.gk.cfg.get()
        if not cfg.remote_control_enabled:
            return await s.respond(rid, False, err="remote_control_disabled", message="Remote control is paused on the laptop")
        if not cfg.allow_power:
            return await s.respond(rid, False, err="disabled_on_laptop", message="'allow_power' is turned off in the laptop settings")
        if m.get("confirm") is not True:
            return await s.respond(rid, False, err="confirm_required", message="This action must be confirmed on the phone")
        log.warning("AUDIT power action '%s' requested by phone '%s' (laptop locked/not ready)", action, s.device_name)
        await s.respond(rid, True, {"scheduled": action, "cancel_within_s": 10 if action in ("restart", "shutdown") else 0})
        loop = asyncio.get_running_loop()
        await self.gk.announce({"sleep": st.SLEEPING, "hibernate": st.SLEEPING, "restart": st.RESTARTING, "shutdown": st.SHUTTING_DOWN}[action])
        loop.call_later(1.5, lambda: loop.run_in_executor(None, self.gk.power.run, action))


class Gatekeeper:
    behind_frontdoor = True

    def __init__(self, cfg: ConfigStore, store, state: st.HostState, broker: UnlockBroker, net_info=lambda: {}, power=None) -> None:
        self.cfg, self.store, self.state, self.broker = cfg, store, state, broker
        self.identity = Identity.load_or_create(store)
        self.auth = AuthService(store, _tokens(store, cfg), lambda: self.cfg.get().refresh_ttl_days)
        self.dispatcher = GatekeeperDispatcher(self)
        self.input = _NoInput()
        self.power = power or ServicePower()
        self._net_info = net_info
        self._sessions: set = set()
        self._runner = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._macs = wake.local_macs()
        self._announced: str | None = None
        state.add_listener(self._on_state)

    # ---- agent-protocol surface used by PhoneSession -------------------------------------------------------------
    def attach_session(self, s) -> None:
        self._sessions.add(s)
        asyncio.get_running_loop().create_task(s.send({"t": "host.state", **self.state.snapshot()}))

    def detach_session(self, s) -> None:
        self._sessions.discard(s)

    def host_info(self) -> dict:
        c = self.cfg.get()
        return {**telemetry.static_info(c.host_name), "version": _version(), "fingerprint": self.identity.fingerprint,
                "monitors": [], "macs": self._macs, "lan": netinfo.lan_addresses(), "wol_port": WOL_PORT, "ice_servers": [],
                "port": c.port, "tunnel_url": self._net_info().get("tunnel_url", ""), "paused": not c.remote_control_enabled,
                "perms": {"allow_power": c.allow_power, "allow_unlock": c.allow_unlock},
                "caps": {"webrtc": False, "presets": []}, "state": self.state.snapshot()}

    # ---- state push ---------------------------------------------------------------------------------------------------
    def _on_state(self, snap: dict) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(lambda: loop.create_task(self._push(snap)))

    async def _push(self, snap: dict) -> None:
        self._announced = None
        for s in list(self._sessions):
            await s.send({"t": "host.state", **snap})

    async def announce(self, state_name: str) -> None:
        """Tell connected phones what is about to happen (sleep/restart/shutdown) before the link goes away."""
        snap = {**self.state.snapshot(), "state": state_name, "can_control": False, "can_unlock": False}
        self._announced = state_name
        for s in list(self._sessions):
            await s.send({"t": "host.state", **snap})

    # ---- lifecycle -------------------------------------------------------------------------------------------------------
    async def start(self, port: int) -> None:
        from aiohttp import web
        self._loop = asyncio.get_running_loop()
        self._runner = web.AppRunner(make_public_app(self), access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, "127.0.0.1", port).start()
        log.info("gatekeeper listening on 127.0.0.1:%d", port)

    async def stop(self) -> None:
        for s in list(self._sessions):
            await s.close(1001, "service stopping")
        if self._runner:
            await self._runner.cleanup()

    async def close_sessions(self, reason: str) -> None:
        for s in list(self._sessions):
            await s.close(4420, reason)


def _tokens(store, cfg: ConfigStore):
    from ..security.tokens import TokenService
    return TokenService(store, cfg.get().session_ttl_seconds)


def _version() -> str:
    from .. import __version__
    return __version__
