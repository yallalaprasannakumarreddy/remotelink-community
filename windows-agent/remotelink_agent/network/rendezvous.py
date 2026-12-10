"""Endpoint rendezvous: how the phone learns the laptop's *current* reachable address with no manual step.

The laptop signs a small record with its long-term identity key (the same P-256 key the phone pinned at pairing) and
publishes it on free, independent channels:

  1. DuckDNS TXT record of <sub>.duckdns.org                      (primary; the phone reads it over DNS-over-HTTPS)
  2. an ntfy.sh topic derived from the identity key               (secondary; used when DuckDNS is unreachable/blocked)

Record format (ASCII, < 200 chars so it fits a TXT record):
    rl1.<b64url(payload)>.<b64url(DER ECDSA-SHA256 signature)>
    payload   = "<issued unix seconds>|<ttl seconds>|<hostname of the tunnel>"      e.g. 1767225600|600|abc-def.trycloudflare.com
    signature = sign(identity, "RL1-endpoint" || payload)

Why signed + expiring:
  * old tunnel URLs disappear by themselves: a record is valid for `ttl` seconds after `issued` and the laptop re-signs it
    every ttl/3 while the tunnel is up (and clears it when the tunnel goes down);
  * a forged or replayed record is rejected by the phone (wrong key / older than the newest record it has seen);
  * the channels are NOT trusted: even a record that verifies only tells the phone *where to try*; the end-to-end
    handshake (pinned key, AES-GCM) is still the trust boundary.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
import time
from dataclasses import dataclass

import aiohttp
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

log = logging.getLogger(__name__)

PREFIX = "rl1"
SIG_CONTEXT = b"RL1-endpoint"
HOST_RE = re.compile(r"^(?=.{4,200}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
DEFAULT_SKEW = 900  # seconds of phone/laptop clock difference tolerated
NTFY_BASE = "https://ntfy.sh"


class RecordError(Exception):
    pass


@dataclass(frozen=True)
class Endpoint:
    host: str
    issued: int
    ttl: int

    @property
    def expires(self) -> int:
        return self.issued + self.ttl

    def url(self) -> str:
        return f"https://{self.host}"


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _unb64u(s: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    except Exception as e:
        raise RecordError("bad base64") from e


def normalise_host(url_or_host: str) -> str:
    h = url_or_host.strip().lower()
    for pre in ("https://", "http://", "wss://"):
        h = h.removeprefix(pre)
    h = h.split("/")[0].split(":")[0]
    if not HOST_RE.match(h):
        raise RecordError(f"not a valid hostname: {url_or_host!r}")
    return h


def sign_endpoint(identity, host: str, ttl: int, issued: int | None = None) -> str:
    """identity needs .sign(bytes) -> DER ECDSA (security.identity.Identity)."""
    payload = f"{int(issued if issued is not None else time.time())}|{int(ttl)}|{normalise_host(host)}".encode("ascii")
    return f"{PREFIX}.{_b64u(payload)}.{_b64u(identity.sign(SIG_CONTEXT + payload))}"


def _parse(record: str) -> tuple[Endpoint, bytes, bytes]:
    parts = record.strip().strip('"').split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise RecordError("not an rl1 record")
    payload, sig = _unb64u(parts[1]), _unb64u(parts[2])
    try:
        issued_s, ttl_s, host = payload.decode("ascii").split("|")
        ep = Endpoint(normalise_host(host), int(issued_s), int(ttl_s))
    except (ValueError, UnicodeDecodeError) as e:
        raise RecordError("malformed payload") from e
    if not 60 <= ep.ttl <= 7200:
        raise RecordError("unreasonable ttl")
    return ep, payload, sig


def parse_unverified(record: str) -> Endpoint:
    """Syntax check only (used by the phone before it has pinned a key, i.e. during first pairing)."""
    return _parse(record)[0]


def verify_endpoint(record: str, spki_der: bytes | None, now: float | None = None, skew: int = DEFAULT_SKEW,
                    newest_seen: int = 0) -> Endpoint:
    """Raises RecordError unless the record is well-formed, signed by `spki_der` (when given), current and not older
    than `newest_seen` (rollback protection)."""
    ep, payload, sig = _parse(record)
    now = time.time() if now is None else now
    if spki_der is not None:
        try:
            key = serialization.load_der_public_key(spki_der)
            assert isinstance(key, ec.EllipticCurvePublicKey)
            key.verify(sig, SIG_CONTEXT + payload, ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, AssertionError, ValueError) as e:
            raise RecordError("bad signature") from e
    if ep.issued > now + skew:
        raise RecordError("issued in the future")
    if now > ep.expires + skew:
        raise RecordError("expired")
    if ep.issued < newest_seen:
        raise RecordError("older than the newest record already seen")
    return ep


def ntfy_topic(spki_der: bytes) -> str:
    """Unguessable-without-the-public-key topic name shared by laptop and phone (both know the pinned key)."""
    return "rl1-" + hashlib.sha256(b"RL1-ntfy-topic" + spki_der).hexdigest()[:32]


class NtfyChannel:
    """Optional secondary channel (free, no account). Publishes the signed record; the phone polls the topic."""

    def __init__(self, spki_der: bytes, base: str = NTFY_BASE) -> None:
        self.topic, self.base = ntfy_topic(spki_der), base.rstrip("/")

    async def publish(self, record: str) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as http:
            async with http.post(f"{self.base}/{self.topic}", data=record.encode("ascii"),
                                 headers={"Cache": "yes", "Title": "RemoteLink endpoint"}) as r:
                if r.status >= 300:
                    raise RuntimeError(f"ntfy HTTP {r.status}" + (" (daily/free-service quota; retry after reset)" if r.status == 429 else ""))


class EndpointPublisher:
    """Keeps the signed record fresh on every channel while a tunnel host is known; clears it when there is none."""

    def __init__(self, agent) -> None:
        self.a = agent
        self.host = ""
        self.record = ""
        self.status = {"state": "idle", "detail": "No tunnel", "host": "", "published": 0.0, "ntfy": "off"}
        self._wake = asyncio.Event()
        self._ntfy_failures = 0

    def set_host(self, host: str) -> None:
        self.host = normalise_host(host) if host else ""
        self._wake.set()

    def trigger(self) -> None:
        self._wake.set()

    def current_record(self) -> str:
        return self.record

    def _interval(self) -> float:
        return max(40.0, self.a.cfg.get().endpoint_ttl_seconds / 3)

    async def run(self) -> None:
        while True:
            try:
                await self.publish_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # never let the publisher die
                log.warning("endpoint publish failed: %s", e)
                self.status.update(state="error", detail=f"{type(e).__name__}: {e}")
            try:
                await asyncio.wait_for(self._wake.wait(), self._interval())
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    async def publish_once(self) -> None:
        cfg = self.a.cfg.get()
        if not self.host:
            self.record = ""
            self.a.duckdns.set_txt("")
            self.status.update(state="idle", detail="No tunnel", host="")
            return
        self.record = sign_endpoint(self.a.identity, self.host, cfg.endpoint_ttl_seconds)
        self.a.duckdns.set_txt(self.record)
        self.status.update(state="published", detail=f"{self.host} (valid {cfg.endpoint_ttl_seconds // 60} min, refreshed automatically)",
                           host=self.host, published=time.time())
        await self._ntfy()

    async def _ntfy(self) -> None:
        if not getattr(self.a.cfg.get(), "rendezvous_ntfy", True) or not self.record:
            self.status["ntfy"] = "off"
            return
        try:
            await NtfyChannel(self.a.identity.spki_der).publish(self.record)
            self._ntfy_failures = 0
            self.status["ntfy"] = "ok"
        except Exception as e:
            self._ntfy_failures += 1
            self.status["ntfy"] = f"unreachable ({str(e)[:160]})"
            log.debug("ntfy publish failed: %s", e)
