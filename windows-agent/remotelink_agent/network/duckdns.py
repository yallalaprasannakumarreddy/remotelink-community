"""DuckDNS dynamic DNS updater (free). Keeps <sub>.duckdns.org pointing at this network's public address (IPv4 and,
when available, IPv6) and carries the signed endpoint record in the TXT record (see network/rendezvous.py).

Networks differ in what they break, so the update tries, in order:
  1. HTTPS with the normal system resolver;
  2. HTTPS to the *same hostname* but with the address obtained over DNS-over-HTTPS (for networks that poison/block
     DuckDNS DNS). The connection still validates the certificate against www.duckdns.org - TLS verification is never
     disabled;
  3. (only if you tick "allow plain HTTP" in settings) HTTP - the token travels unencrypted, so this is off by default.
When everything fails the status says so, and the update is retried with back-off; nothing needs manual action.
"""
from __future__ import annotations

import asyncio
import logging
import socket
import ssl
import time

import aiohttp
from aiohttp.abc import AbstractResolver

from . import netinfo

log = logging.getLogger(__name__)
INTERVAL = 300
UPDATE_HOST = "www.duckdns.org"
UPDATE_PATH = "/update"
# DoH servers addressed by IP literal so they work even when the local resolver is the thing that is broken
DOH_ENDPOINTS = [
    "https://1.1.1.1/dns-query",
    "https://8.8.8.8/resolve",
    "https://cloudflare-dns.com/dns-query",
    "https://dns.google/resolve",
]


async def doh_a_records(name: str, endpoints: list[str] | None = None, ssl_context: ssl.SSLContext | None = None) -> list[str]:
    """IPv4 addresses for `name` via DNS-over-HTTPS (first endpoint that answers wins)."""
    for ep in endpoints or DOH_ENDPOINTS:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as http:
                async with http.get(ep, params={"name": name, "type": "A"}, headers={"accept": "application/dns-json"},
                                    ssl=ssl_context) as r:
                    if r.status != 200:
                        continue
                    data = await r.json(content_type=None)
            allowed = ("public", "loopback", "private") if ssl_context is not None else ("public",)  # tests inject a CA
            ips = [a["data"] for a in data.get("Answer", [])
                   if a.get("type") == 1 and netinfo.classify_ip(a.get("data", "")) in allowed]
            if ips:
                return ips
        except Exception as e:
            log.debug("DoH via %s failed: %s", ep, e)
    return []


class _FixedResolver(AbstractResolver):
    """Resolves exactly one hostname to given addresses; the URL (and therefore SNI + certificate check) is unchanged."""

    def __init__(self, host: str, ips: list[str]) -> None:
        self.host, self.ips = host, ips

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> list[dict]:
        if host != self.host:
            raise OSError(f"unexpected host {host}")
        return [{"hostname": host, "host": ip, "port": port, "family": socket.AF_INET, "proto": 0, "flags": 0} for ip in self.ips]

    async def close(self) -> None:
        pass


class DuckDnsUpdater:
    def __init__(self, agent) -> None:
        self.a = agent
        self._wake = asyncio.Event()
        self._txt = ""
        self._txt_sent = ""
        self.status = {"state": "disabled", "detail": "Not configured", "ip": "", "last": 0.0, "via": ""}
        # test hooks (production keeps the defaults)
        self.base_host, self.base_port, self.ssl_context = UPDATE_HOST, 443, None
        self.doh_endpoints: list[str] | None = None
        self.doh_ssl_context: ssl.SSLContext | None = None

    def token(self) -> str:
        return self.a.store.get("duckdns_token") or ""

    def set_token(self, token: str) -> None:
        self.a.store.set("duckdns_token", token.strip())
        self.trigger()

    def trigger(self) -> None:
        self._wake.set()

    def set_txt(self, value: str) -> None:
        if value != self._txt:
            self._txt = value
            self.trigger()

    async def run(self) -> None:
        failures = 0
        while True:
            ok = False
            try:
                ok = await self.update()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.status.update(state="error", detail=f"{type(e).__name__}: {e}")
                log.warning("DuckDNS update failed: %s", e)
            failures = 0 if ok else min(failures + 1, 6)
            wait = INTERVAL if ok or self.status["state"] == "disabled" else min(INTERVAL, 20 * 2 ** failures)
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    # ---- transport strategies ------------------------------------------------------------------------------
    def _url(self, scheme: str) -> str:
        port = "" if (scheme == "https" and self.base_port == 443) or (scheme == "http" and self.base_port == 80) else f":{self.base_port}"
        return f"{scheme}://{self.base_host}{port}{UPDATE_PATH}"

    async def _get(self, params: dict, scheme: str = "https", resolver: AbstractResolver | None = None) -> str:
        conn = aiohttp.TCPConnector(resolver=resolver) if resolver else aiohttp.TCPConnector()
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=15)) as http:
            async with http.get(self._url(scheme), params=params, ssl=self.ssl_context if scheme == "https" else None) as r:
                return await r.text()

    async def _request(self, params: dict) -> tuple[str, str]:
        """Returns (response text, strategy name). Raises the last error when every strategy fails."""
        errors: list[str] = []
        try:
            return await self._get(params), "https"
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
            errors.append(f"https: {type(e).__name__}")
            log.info("DuckDNS over HTTPS failed (%s); trying DNS-over-HTTPS resolution", type(e).__name__)
        cfg = self.a.cfg.get()
        if cfg.duckdns_doh_fallback:
            ips = await doh_a_records(self.base_host, self.doh_endpoints, self.doh_ssl_context)
            if ips:
                try:
                    return await self._get(params, resolver=_FixedResolver(self.base_host, ips)), "https via DoH"
                except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
                    errors.append(f"https via DoH: {type(e).__name__}")
            else:
                errors.append("DoH: no answer")
        if cfg.duckdns_allow_http:
            try:
                return await self._get(params, scheme="http"), "http (unencrypted, opted in)"
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
                errors.append(f"http: {type(e).__name__}")
        raise ConnectionError("DuckDNS unreachable (" + "; ".join(errors) + ")")

    # ---- one update --------------------------------------------------------------------------------------------
    async def update(self) -> bool:
        sub, token = self.a.cfg.get().duckdns_subdomain, self.token()
        if not sub or not token:
            self.status.update(state="disabled", detail="Enter your DuckDNS subdomain and token in Settings")
            return False
        params = {"domains": sub, "token": token, "ip": "", "verbose": "true"}
        v6 = await netinfo.public_ip(v6=True)
        if v6:
            params["ipv6"] = v6
        if self._txt:
            params["txt"] = self._txt
        elif self._txt_sent:
            params["txt"] = ""
            params["clear"] = "true"
        sending = self._txt
        try:
            text, via = await self._request(params)
        except ConnectionError as e:
            self.status.update(state="error", detail=str(e))
            log.warning("%s", e)
            return False
        lines = text.strip().splitlines()
        if lines and lines[0] == "OK":
            ip = lines[1] if len(lines) > 1 else ""
            self._txt_sent = sending
            self.status.update(state="ok", detail=f"{sub}.duckdns.org -> {ip}", ip=ip, last=time.time(), via=via)
            log.info("DuckDNS updated: %s.duckdns.org (%s)", sub, via)
            return True
        self.status.update(state="error", detail="DuckDNS rejected the update (check subdomain and token)")
        return False
