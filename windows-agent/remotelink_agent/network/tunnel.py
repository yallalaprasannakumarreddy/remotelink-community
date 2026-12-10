"""Cloudflare Tunnel supervisor (free, third-party). Runs `cloudflared` and keeps the phone able to find it:

  auto/quick : random https://*.trycloudflare.com URL (no account, no domain). Every time the URL changes - reboot,
               cloudflared restart, watchdog restart - the new host is signed and published (network/rendezvous.py), the
               old one expires on its own, and the phone picks the newest record automatically.
  named      : your own hostname via a tunnel token (needs a domain you already own).

The tunnel only forwards to the loopback listener (the RemoteLink service's front door, or the agent in standalone mode);
the end-to-end encrypted channel is still the trust boundary - Cloudflare is just a pipe.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import sys
from pathlib import Path

import aiohttp
import psutil

from .. import paths

log = logging.getLogger(__name__)
URL_RE = re.compile(r"https://((?!api\.)[a-z0-9-]+\.trycloudflare\.com)(?![a-z0-9.-])")
HEALTH_EVERY, HEALTH_FAILS_BEFORE_RESTART = 60, 3


class TunnelManager:
    def __init__(self, agent) -> None:
        self.a = agent
        self.status = {"state": "off", "url": "", "detail": "Tunnel is off", "restarts": 0}
        self._proc: asyncio.subprocess.Process | None = None
        self._wake = asyncio.Event()
        self._health_task: asyncio.Task | None = None
        self.health_url_override = ""  # tests
        self.health_every = HEALTH_EVERY

    def trigger(self) -> None:
        self._wake.set()

    # ---- helpers ---------------------------------------------------------------------------------------------
    def exe(self) -> str | None:
        """Which cloudflared to run. In service mode (the service is LocalSystem) ONLY the admin-protected install
        directory is used: neither the user-editable config (`cloudflared_path`) nor PATH may redirect SYSTEM to an
        arbitrary program. Standalone (per-user) mode keeps the old, more flexible lookup."""
        if paths.use_shared():
            cands = [str(paths.bin_dir() / "cloudflared.exe"), str(paths.bin_dir() / "cloudflared")]
        else:
            cfg = self.a.cfg.get()
            cands = [cfg.cloudflared_path, shutil.which("cloudflared"), str(paths.bin_dir() / "cloudflared.exe"),
                     str(paths.legacy_bin_dir() / "cloudflared.exe"), str(paths.bin_dir() / "cloudflared")]
        for cand in cands:
            if cand and Path(cand).exists():
                return str(cand)
        return None

    def set_token(self, token: str) -> None:
        self.a.store.set("cf_tunnel_token", token.strip())
        self.trigger()

    def effective_mode(self) -> str:
        m = self.a.cfg.get().tunnel_mode
        return "quick" if m == "auto" else m

    def _set(self, state: str, detail: str, url: str = "") -> None:
        restarts = self.status.get("restarts", 0)
        self.status = {"state": state, "url": url, "detail": detail, "restarts": restarts}
        pub = getattr(self.a, "publisher", None)
        if pub is not None:
            pub.set_host(url.removeprefix("https://") if state == "up" else "")

    @staticmethod
    def kill_stale(exe: str) -> int:
        """cloudflared children orphaned by a previous run of this service/agent would keep an old tunnel (and an old URL)
        alive. Only processes started from *our* executable path are touched."""
        n = 0
        target = str(Path(exe).resolve()).lower()
        victims = []
        for p in psutil.process_iter(["name", "exe"]):
            try:
                if (p.info["name"] or "").lower().startswith("cloudflared") and p.info["exe"] and \
                        str(Path(p.info["exe"]).resolve()).lower() == target:
                    p.terminate()
                    victims.append(p)
                    n += 1
            except (psutil.Error, OSError):
                continue
        if victims:
            psutil.wait_procs(victims, timeout=3)
        return n

    # ---- main loop -----------------------------------------------------------------------------------------------
    async def run(self) -> None:
        backoff = 5
        while True:
            cfg = self.a.cfg.get()
            mode = self.effective_mode()
            if mode == "off":
                self._set("off", "Tunnel is off")
                await self._sleep(30)
                continue
            exe = self.exe()
            token = self.a.store.get("cf_tunnel_token") or ""
            if not exe:
                if cfg.tunnel_mode == "auto":
                    self._set("unavailable", "cloudflared is not installed (re-run install.ps1) - internet access then needs "
                                             "DuckDNS + a router port-forward")
                else:
                    self._set("error", "cloudflared.exe not found (run install.ps1 or set its path)")
                await self._sleep(60)
                continue
            if mode == "named":
                if not token:
                    self._set("error", "Enter the Cloudflare tunnel token in Settings")
                    await self._sleep(30)
                    continue
                args = [exe, "tunnel", "--no-autoupdate", "run", "--token", token]
            else:
                args = [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{cfg.loopback_port}"]
            self._set("starting", "Starting cloudflared...")
            try:
                await asyncio.get_running_loop().run_in_executor(None, self.kill_stale, exe)
                flags = 0x08000000 if sys.platform == "win32" else 0
                self._proc = await asyncio.create_subprocess_exec(
                    *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, creationflags=flags)
                async for raw in self._proc.stdout:
                    line = raw.decode("utf-8", "replace")
                    if mode == "quick" and (m := URL_RE.search(line)):
                        url = m.group(0)
                        if url != self.status.get("url"):
                            log.info("quick tunnel up: %s", url)
                            self._set("up", "Quick tunnel is up", url)
                            self._start_health(url)
                        backoff = 5
                    elif mode == "named" and "Registered tunnel connection" in line:
                        host = cfg.named_tunnel_hostname
                        self._set("up", "Named tunnel is up", f"https://{host}" if host else "")
                        if host:
                            self._start_health(f"https://{host}")
                        backoff = 5
                await self._proc.wait()
            except asyncio.CancelledError:
                await self.stop()
                raise
            except Exception as e:
                log.warning("cloudflared failed: %s", e)
            self._stop_health()
            self.status["restarts"] = self.status.get("restarts", 0) + 1
            self._set("error", "cloudflared stopped; restarting")
            await self._sleep(backoff)
            backoff = min(backoff * 2, 60)

    # ---- health watchdog: a quick tunnel that stopped forwarding is replaced (new URL, re-published) -------------
    def _start_health(self, url: str) -> None:
        self._stop_health()
        self._health_task = asyncio.create_task(self._health(url), name="tunnel-health")

    def _stop_health(self) -> None:
        if self._health_task:
            self._health_task.cancel()
            self._health_task = None

    async def _health(self, url: str) -> None:
        fails = 0
        await asyncio.sleep(min(20, self.health_every))  # the new hostname needs a moment to propagate
        while True:
            ok = False
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
                    async with http.get(self.health_url_override or f"{url}/health") as r:
                        ok = r.status == 200 and "RemoteLink" in await r.text()
            except Exception as e:
                log.debug("tunnel health probe failed: %s", e)
            fails = 0 if ok else fails + 1
            if fails >= HEALTH_FAILS_BEFORE_RESTART:
                log.warning("tunnel %s does not answer; restarting cloudflared for a fresh URL", url)
                self._terminate()
                return
            await asyncio.sleep(self.health_every)

    def _terminate(self) -> None:
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.terminate()
            except ProcessLookupError:
                pass

    async def _sleep(self, s: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), s)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    async def stop(self) -> None:
        self._stop_health()
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), 5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        pub = getattr(self.a, "publisher", None)
        if pub is not None:
            pub.set_host("")
