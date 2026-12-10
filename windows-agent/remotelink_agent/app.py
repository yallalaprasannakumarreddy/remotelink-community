"""AgentApp: owns every service (servers, controllers, network helpers) and exposes a status snapshot for the UI."""
from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from aiohttp import web

from . import __version__, paths
from .config import ConfigStore
from .control import telemetry, wake, win32
from .control.apps import AppController
from .control.inputs import InputController
from .control.system import SystemController
from .network import netinfo
from .network.duckdns import DuckDnsUpdater
from .network.tunnel import TunnelManager
from .network.upnp import UpnpMapper
from .security.accounts import AuthService
from .security.identity import Identity
from .security.secure_store import SecureStore
from .security.tokens import TokenService
from .server.dispatcher import Dispatcher
from .server.local_ui import LocalUI
from .server.public import PhoneSession, make_public_app
from .service.client import ServiceClient
from .stream import capture
from .stream.rtc import HAVE_RTC

log = logging.getLogger(__name__)
WOL_PORT = 9


class AgentApp:
    def __init__(self, cfg: ConfigStore | None = None, store: SecureStore | None = None, backend=None,
                 grabber_factory=None, service_mode: bool | None = None, service_client: ServiceClient | None = None) -> None:
        # service mode: the RemoteLink service owns the public port, the tunnel and DuckDNS; this agent is the desktop
        # backend behind it (loopback only) and registers/reports lock state over the broker pipe.
        self.service_mode = paths.use_shared() if service_mode is None else service_mode
        self.behind_frontdoor = self.service_mode
        self.service = (service_client or ServiceClient()) if self.service_mode else None
        self.cfg = cfg or ConfigStore()
        self.store = store or SecureStore()
        c = self.cfg.get()
        self.identity = Identity.load_or_create(self.store)
        self.tokens = TokenService(self.store, c.session_ttl_seconds)
        self.auth = AuthService(self.store, self.tokens, lambda: self.cfg.get().refresh_ttl_days)
        self.input = InputController(backend or win32.Win32Backend(), self.monitors)
        self.system = SystemController(self.input)
        self.apps = AppController()
        self.grabber = capture.ScreenGrabber(grabber_factory or capture.MssSource)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rl-worker")
        self.dispatcher = Dispatcher(self)
        self.local_ui = LocalUI(self)
        self.duckdns, self.upnp, self.tunnel = DuckDnsUpdater(self), UpnpMapper(self), TunnelManager(self)
        self.started_at = time.time()
        self.errors: list[str] = []
        self.net: dict = {"public_ip": "", "kind": "unknown", "public_v6": ""}
        self._phone: PhoneSession | None = None
        self._runner: web.AppRunner | None = None
        self._tasks: list[asyncio.Task] = []
        self._mon: tuple[float, list[dict]] = (0.0, [])
        self._macs: list[str] = []
        self._lan: list[dict] = []

    # ---- helpers ---------------------------------------------------------------------------------
    def monitors(self) -> list[dict]:
        ts, cached = self._mon
        if time.time() - ts > 5:
            try:
                cached = capture.list_monitors()
            except Exception as e:
                log.debug("monitor query failed: %s", e)
            self._mon = (time.time(), cached)
        return cached

    @property
    def phone(self) -> PhoneSession | None:
        return self._phone

    def attach_session(self, s: PhoneSession) -> None:
        old, self._phone = self._phone, s
        if old is not None and old is not s:
            asyncio.get_running_loop().create_task(old.close(4409, "replaced by a newer connection"))
        self._ui_changed()

    def detach_session(self, s: PhoneSession) -> None:
        if self._phone is s:
            self._phone = None
            self._ui_changed()

    def _ui_changed(self) -> None:
        try:
            asyncio.get_running_loop().create_task(self.local_ui.notify_phone_state())
        except RuntimeError:
            pass

    def host_info(self) -> dict:
        c = self.cfg.get()
        return {
            **telemetry.static_info(c.host_name), "version": __version__, "fingerprint": self.identity.fingerprint,
            "monitors": self.monitors(), "macs": self._macs, "lan": self._lan, "wol_port": WOL_PORT,
            "ice_servers": c.ice_servers, "port": c.port, "tunnel_url": self.tunnel.status.get("url", ""),
            "paused": not c.remote_control_enabled, "state": {"state": "ready", "can_control": True},
            "perms": {k: getattr(c, k) for k in ("allow_input", "allow_screen", "allow_system", "allow_power",
                                                  "allow_apps", "allow_run_command", "allow_phone_control")},
            "caps": {"webrtc": HAVE_RTC, "presets": ["auto", "high", "balanced", "low_latency", "data_saver"]},
        }

    def _err(self, msg: str) -> None:
        log.error(msg)
        self.errors.append(msg)

    # ---- lifecycle -----------------------------------------------------------------------------------
    async def start(self, tls: bool = True, network: bool = True) -> None:
        c = self.cfg.get()
        self._runner = web.AppRunner(make_public_app(self), access_log=None)
        await self._runner.setup()
        if self.service_mode:
            try:
                await web.TCPSite(self._runner, "127.0.0.1", c.agent_internal_port).start()
                log.info("desktop backend listening on 127.0.0.1:%d (behind the RemoteLink service)", c.agent_internal_port)
            except OSError as e:
                self._err(f"Cannot listen on backend port {c.agent_internal_port}: {e}")
        else:
            if tls:
                try:
                    await web.TCPSite(self._runner, None, c.port, ssl_context=self.identity.ssl_context()).start()
                    log.info("listening (TLS) on port %d", c.port)
                except OSError as e:
                    self._err(f"Cannot listen on port {c.port}: {e}. Change the port in Settings.")
            try:
                await web.TCPSite(self._runner, "127.0.0.1", c.loopback_port).start()
            except OSError as e:
                self._err(f"Cannot listen on loopback port {c.loopback_port}: {e}")
        try:
            await self.local_ui.start()
        except OSError as e:
            self._err(f"Cannot start the local phone console on port {c.local_ui_port}: {e}")
        self._tasks = [asyncio.create_task(self._resume_watchdog(), name="resume-watchdog")]
        if self.service is not None:
            self.service.start()
        if network and not self.service_mode:
            self._tasks += [asyncio.create_task(t.run(), name=n) for n, t in
                            (("duckdns", self.duckdns), ("upnp", self.upnp), ("tunnel", self.tunnel))]
            self._tasks.append(asyncio.create_task(self._net_refresh(), name="net-refresh"))
        self._macs = await asyncio.get_running_loop().run_in_executor(self.executor, wake.local_macs)
        self._lan = netinfo.lan_addresses()
        log.info("RemoteLink agent %s started (fingerprint %s)", __version__, self.identity.fingerprint_short)

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._phone:
            await self._phone.close(1001, "agent stopping")
        await self.tunnel.stop()
        if self.service is not None:
            self.service.stop()
        await self.local_ui.stop()
        if self._runner:
            await self._runner.cleanup()
        self.executor.shutdown(wait=False, cancel_futures=True)

    async def _net_refresh(self) -> None:
        while True:
            ip = await netinfo.public_ip()
            self.net = {"public_ip": ip or "", "kind": netinfo.classify_ip(ip) if ip else "unknown",
                        "public_v6": await netinfo.public_ip(v6=True) or ""}
            self._lan = netinfo.lan_addresses()
            await asyncio.sleep(300)

    async def _resume_watchdog(self) -> None:
        last = time.time()
        while True:
            await asyncio.sleep(5)
            now = time.time()
            if now - last > 20:  # the loop was frozen: the PC slept
                log.info("resume from sleep detected; refreshing network registration")
                self.duckdns.trigger(), self.upnp.trigger(), self.tunnel.trigger()
                self._lan = netinfo.lan_addresses()
            last = now

    # ---- status for the settings window ----------------------------------------------------------------
    def status(self) -> dict:
        c, p = self.cfg.get(), self._phone
        st = {
            "version": __version__, "uptime": int(time.time() - self.started_at), "paused": not c.remote_control_enabled,
            "account": self.auth.username(), "has_account": self.auth.has_account(), "pairing_open": self.auth.pairing_open(),
            "devices": self.auth.devices(),
            "phone": None if p is None else {"name": p.device_name, "ip": p.ip, "rtt": p.rtt_ms, "since": p.connected_at,
                                             "streaming": p.screen.active, "transport": p.screen.transport},
            "fingerprint": self.identity.fingerprint_short, "port": c.port,
            "net": self.net, "duckdns": self.duckdns.status, "upnp": self.upnp.status, "tunnel": self.tunnel.status,
            "errors": self.errors[-4:], "admin": win32.is_admin(), "lan": [a["ip"] for a in self._lan],
            "viewer_url": self.local_ui.url(), "service_mode": self.service_mode,
        }
        if self.service is not None:  # network + unlock status belongs to the service
            svc = self.service.status()
            st["service"] = {"connected": self.service.connected, "state": svc.get("state"), "unlock": svc.get("unlock")}
            if svc.get("ok"):
                st.update(net=svc.get("net", st["net"]), duckdns=svc.get("duckdns", st["duckdns"]), upnp=svc.get("upnp", st["upnp"]),
                          tunnel=svc.get("tunnel", st["tunnel"]), endpoint=svc.get("endpoint"))
                st["errors"] = (svc.get("errors") or []) + st["errors"]
        return st
