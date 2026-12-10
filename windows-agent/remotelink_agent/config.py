"""Non-secret settings (JSON config.json in the state dir: %APPDATA%\\RemoteLink, or %ProgramData%\\RemoteLink once the
service is installed). Secrets live in security/secure_store."""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Callable

from . import paths

log = logging.getLogger(__name__)

PRESETS = ("auto", "high", "balanced", "low_latency", "data_saver")
CODECS = ("auto", "h264", "vp8")
TUNNEL_MODES = ("off", "auto", "quick", "named")


@dataclass
class Config:
    host_name: str = field(default_factory=socket.gethostname)
    port: int = 8443  # public TLS listener: this is the port you forward on the router
    loopback_port: int = 8444  # plain listener on 127.0.0.1 only (origin for the tunnel)
    local_ui_port: int = 8765  # phone-viewer UI on 127.0.0.1 only
    duckdns_subdomain: str = ""  # e.g. "example-subdomain" for example-subdomain.duckdns.org
    enable_upnp: bool = True
    tunnel_mode: str = "auto"  # auto (quick tunnel when cloudflared is installed) | quick | named | off
    named_tunnel_hostname: str = ""
    cloudflared_path: str = ""
    remote_control_enabled: bool = True  # master switch (tray: pause)
    allow_input: bool = True
    allow_screen: bool = True
    allow_system: bool = True
    allow_power: bool = True
    allow_apps: bool = True
    allow_run_command: bool = True
    allow_phone_control: bool = True  # laptop -> phone direction from the local viewer
    allow_unlock: bool = True  # phone may request a real Windows unlock (needs the credential provider + stored credential)
    stream_preset: str = "auto"
    stream_codec: str = "auto"
    stream_max_fps: int = 30
    stream_max_width: int = 1600
    ice_servers: list = field(
        default_factory=lambda: ["stun:stun.l.google.com:19302", "stun:stun.cloudflare.com:3478"]
    )
    agent_internal_port: int = 8446  # service mode: the user agent listens here (loopback); the service owns `port`
    gatekeeper_port: int = 8447  # service mode: the service's own loopback endpoint used while no desktop agent is running
    endpoint_ttl_seconds: int = 3600  # validity of the signed endpoint record (old tunnel URLs expire after this)
    duckdns_doh_fallback: bool = True  # resolve duckdns.org via DNS-over-HTTPS when the local resolver blocks it (TLS still verified)
    rendezvous_ntfy: bool = True  # also publish the signed endpoint on a free ntfy.sh topic (works when DuckDNS is blocked)
    duckdns_allow_http: bool = False  # last resort: plain-HTTP update (sends the DuckDNS token unencrypted) - off by default
    start_with_windows: bool = True
    log_level: str = "INFO"
    session_ttl_seconds: int = 900  # access token lifetime
    refresh_ttl_days: int = 30

    def validate(self) -> None:
        ports = ("port", "loopback_port", "local_ui_port", "agent_internal_port", "gatekeeper_port")
        for name in ports:
            v = getattr(self, name)
            if not isinstance(v, int) or not 1024 <= v <= 65535:
                raise ValueError(f"{name} must be 1024-65535")
        if len({getattr(self, n) for n in ports}) != len(ports):
            raise ValueError("all RemoteLink ports must differ")
        self.endpoint_ttl_seconds = max(120, min(3600, int(self.endpoint_ttl_seconds)))
        if self.stream_preset not in PRESETS:
            raise ValueError("bad stream_preset")
        if self.stream_codec not in CODECS:
            raise ValueError("bad stream_codec")
        if self.tunnel_mode not in TUNNEL_MODES:
            raise ValueError("bad tunnel_mode")
        self.stream_max_fps = max(5, min(60, int(self.stream_max_fps)))
        self.stream_max_width = max(480, min(3840, int(self.stream_max_width)))
        sub = self.duckdns_subdomain.strip().lower().removesuffix(".duckdns.org")
        if sub and not all(c.isalnum() or c == "-" for c in sub):
            raise ValueError("DuckDNS subdomain may only contain letters, digits and '-'")
        self.duckdns_subdomain = sub


class ConfigStore:
    """Thread-safe load/save with change listeners."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (paths.state_dir() / "config.json")
        self._lock = threading.RLock()
        self._listeners: list[Callable[[Config], None]] = []
        self._sig: tuple | None = None
        self._cfg = self._load()

    def _file_sig(self) -> tuple | None:
        try:
            st = self.path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def reload_if_changed(self) -> bool:
        """The service and the agent share one config.json: pick up the other process's edits. Returns True when changed."""
        with self._lock:
            if self._file_sig() == self._sig:
                return False
            self._cfg = self._load()
            new, listeners = self._cfg, list(self._listeners)
        for fn in listeners:
            try:
                fn(new)
            except Exception:
                log.exception("config listener failed")
        return True

    def _load(self) -> Config:
        cfg = Config()
        self._sig = self._file_sig()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(Config)}
            for k, v in data.items():
                if k in known:
                    setattr(cfg, k, v)
            cfg.validate()
        except FileNotFoundError:
            pass
        except Exception as e:  # corrupt or invalid file: keep defaults, do not crash
            log.warning("config unreadable (%s); using defaults", e)
            cfg = Config()
        return cfg

    def get(self) -> Config:
        with self._lock:
            return self._cfg

    def update(self, **changes) -> Config:
        with self._lock:
            new = Config(**{**asdict(self._cfg), **changes})
            new.validate()
            self._cfg = new
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(new), indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
            self._sig = self._file_sig()
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(new)
            except Exception:
                log.exception("config listener failed")
        return new

    def subscribe(self, fn: Callable[[Config], None]) -> None:
        self._listeners.append(fn)
