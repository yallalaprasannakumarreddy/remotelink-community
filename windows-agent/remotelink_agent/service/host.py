"""ServiceHost: everything the always-on component runs, assembled so it works as a Windows service (winservice.py) and,
for development and tests, as a plain process on any OS (`python -m remotelink_agent --service-console`).

Owns: shared account/identity store, config reload, HostState, CredentialVault + UnlockBroker, the two IPC endpoints,
the Gatekeeper, the FrontDoor (public TLS port + tunnel origin), and the free-networking tasks (DuckDNS, UPnP, Cloudflare
tunnel, signed endpoint publisher). The user agent is optional: without it the phone still gets "locked / signing in".
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time

from .. import __version__, paths
from ..config import ConfigStore
from ..network import netinfo
from ..network.duckdns import DuckDnsUpdater
from ..network.rendezvous import EndpointPublisher
from ..network.tunnel import TunnelManager
from ..network.upnp import UpnpMapper
from ..security.secure_store import SecureStore
from . import ipc, state as st
from .broker import UnlockBroker
from .frontdoor import FrontDoor
from .gatekeeper import Gatekeeper
from .vault import CredentialVault

log = logging.getLogger(__name__)

# Named-pipe security descriptors (Windows). SY=SYSTEM BA=Administrators IU=interactively logged-on users.
BROKER_SDDL = "D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGW;;;IU)"      # agent -> service; SIDs narrowed to the console user at runtime
CREDPROV_SDDL = "D:P(A;;GA;;;SY)"                                # LogonUI (SYSTEM) only


class ServiceHost:
    def __init__(self, cfg: ConfigStore | None = None, store: SecureStore | None = None, vault: CredentialVault | None = None,
                 validator=None, power=None, console_sid=None, ipc_names: tuple[str, str] | None = None) -> None:
        self.cfg = cfg or ConfigStore()
        self.store = store or SecureStore()
        self.state = st.HostState()
        self.vault = vault or CredentialVault()
        self.net: dict = {"public_ip": "", "kind": "unknown", "public_v6": ""}
        self.broker = UnlockBroker(self.state, self.vault, lambda: self.cfg.get().allow_unlock, validator, self.network_status)
        self.gatekeeper = Gatekeeper(self.cfg, self.store, self.state, self.broker,
                                     net_info=lambda: {"tunnel_url": self.tunnel.status.get("url", "")}, power=power)
        self.identity = self.gatekeeper.identity
        self.errors: list[str] = []
        self.started_at = time.time()
        self._console_sid = console_sid
        self.ipc_names = ipc_names or (ipc.BROKER_PIPE, ipc.CREDPROV_PIPE)
        # network helpers expect an "agent" with cfg/store/identity + each other
        self.duckdns, self.upnp, self.tunnel = DuckDnsUpdater(self), UpnpMapper(self), TunnelManager(self)
        self.publisher = EndpointPublisher(self)
        self.frontdoor = FrontDoor(self.identity, self._route, port=self.cfg.get().port, loopback_port=self.cfg.get().loopback_port)
        self._servers: list[ipc.IpcServer] = []
        self._tasks: list[asyncio.Task] = []
        self._last_ready: bool | None = None
        self.state.add_listener(self._on_state_change)
        self._loop: asyncio.AbstractEventLoop | None = None

    # ---- routing -----------------------------------------------------------------------------------------------------
    def _route(self) -> tuple[str, int, str]:
        c = self.cfg.get()
        if self.state.snapshot()["can_control"]:
            return "127.0.0.1", c.agent_internal_port, "agent"
        return "127.0.0.1", c.gatekeeper_port, "gatekeeper"

    def _on_state_change(self, snap: dict) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        ready = snap["can_control"]
        if ready != self._last_ready:
            self._last_ready = ready
            # connections to the backend that no longer matches are dropped; the phone reconnects to the right one
            loop.call_soon_threadsafe(lambda: self.frontdoor.drop("gatekeeper" if ready else "agent"))
            loop.call_soon_threadsafe(lambda: loop.create_task(self.gatekeeper.close_sessions("desktop state changed")) if ready else None)

    # ---- status (for the agent UI) -----------------------------------------------------------------------------------
    def network_status(self) -> dict:
        return {"net": self.net, "duckdns": self.duckdns.status, "upnp": self.upnp.status, "tunnel": self.tunnel.status,
                "endpoint": self.publisher.status, "errors": self.errors[-4:] + self.frontdoor.errors[-2:], "version": __version__,
                "uptime": int(time.time() - self.started_at), "tunnel_url": self.tunnel.status.get("url", "")}

    def _agent_sids(self) -> set[str] | None:
        """Who may talk to the broker pipe: SYSTEM and the user signed in at the console - nobody else, even if the pipe's
        DACL would let them connect. `console_sid=None` (development/tests) disables the narrowing."""
        if self._console_sid is None:
            return None
        sid = self._console_sid()
        return {sid, ipc.SYSTEM_SID} if sid else {ipc.SYSTEM_SID}

    # ---- lifecycle -----------------------------------------------------------------------------------------------------
    async def start(self, tls: bool = True, network: bool = True, ipc_enabled: bool = True) -> None:
        self._loop = asyncio.get_running_loop()
        c = self.cfg.get()
        await self.gatekeeper.start(c.gatekeeper_port)
        await self.frontdoor.start(tls=tls)
        if ipc_enabled:
            b = ipc.IpcServer(self.ipc_names[0], self.broker.handle_agent, allowed_sids=self._agent_sids, sddl=BROKER_SDDL)
            cp = ipc.IpcServer(self.ipc_names[1], self.broker.handle_credprov, allowed_sids={ipc.SYSTEM_SID},
                               allowed_images=(), sddl=CREDPROV_SDDL, max_clients=4)
            for s in (b, cp):
                s.start()
                self._servers.append(s)
        self._tasks = [asyncio.create_task(self._housekeeping(), name="housekeeping")]
        if network:
            self._tasks += [asyncio.create_task(t.run(), name=n) for n, t in
                            (("duckdns", self.duckdns), ("upnp", self.upnp), ("tunnel", self.tunnel), ("publisher", self.publisher))]
            self._tasks.append(asyncio.create_task(self._net_refresh(), name="net-refresh"))
        log.info("RemoteLink service host %s started (fingerprint %s)", __version__, self.identity.fingerprint_short)

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for s in self._servers:
            s.stop()
        await self.tunnel.stop()
        await self.gatekeeper.stop()
        await self.frontdoor.stop()

    async def _housekeeping(self) -> None:
        while True:
            await asyncio.sleep(1)
            self.broker.tick()
            if self.cfg.reload_if_changed():
                log.info("configuration changed on disk; refreshing network registration")
                for t in (self.duckdns, self.upnp, self.tunnel, self.publisher):
                    t.trigger()
            # the agent may have been started/stopped by the user: keep the front door's view fresh
            self.broker.refresh_flags()

    async def _net_refresh(self) -> None:
        while True:
            ip = await netinfo.public_ip()
            self.net = {"public_ip": ip or "", "kind": netinfo.classify_ip(ip) if ip else "unknown",
                        "public_v6": await netinfo.public_ip(v6=True) or ""}
            await asyncio.sleep(300)

    # ---- events from Windows (called by winservice.py, any thread) ------------------------------------------------------
    def on_resume(self) -> None:
        self.state.on_power_event("resume")
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: [t.trigger() for t in (self.duckdns, self.upnp, self.tunnel, self.publisher)])


class ThreadedHost:
    """Runs a ServiceHost on its own event-loop thread (used by tests and the console runner)."""

    def __init__(self, host: ServiceHost, **start_kw) -> None:
        self.host, self.kw = host, start_kw
        self.loop = asyncio.new_event_loop()
        self._ready, self._stop = threading.Event(), None
        self._thread = threading.Thread(target=self._main, daemon=True, name="service-host")

    def start(self) -> "ThreadedHost":
        self._thread.start()
        self._ready.wait(20)
        return self

    def _main(self) -> None:
        asyncio.set_event_loop(self.loop)

        async def go() -> None:
            self._stop = asyncio.Event()
            await self.host.start(**self.kw)
            self._ready.set()
            await self._stop.wait()
            await self.host.stop()
            pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        self.loop.run_until_complete(go())

    def stop(self) -> None:
        if self._stop:
            self.loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(10)


def run_console() -> int:
    """Development: run the service host in the foreground on any OS."""
    host = ServiceHost()
    th = ThreadedHost(host).start()
    try:
        while th._thread.is_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        th.stop()
    return 0
