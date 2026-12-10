"""The service's front door: owns the public TLS port and the loopback tunnel-origin port.

It is a small L4 relay with exactly one HTTP-aware step. For every new connection it
  1. terminates TLS (public port only) with the laptop identity certificate - the phone pins that key,
  2. reads the first HTTP request head, REMOVES any client-supplied CF-Connecting-IP / X-RL-Client-IP / X-Forwarded-For
     and sets X-RL-Client-IP itself (socket peer; or Cloudflare's header only on the loopback/tunnel listener) - so a
     direct attacker cannot forge an address to dodge per-IP rate limiting,
  3. forces `Connection: close` for anything that is not a WebSocket upgrade (so only the first request on a connection
     ever needs rewriting),
  4. connects to the backend chosen *now*: the user agent when the desktop is ready, otherwise the gatekeeper (which knows
     how to say "locked / sleeping" and how to unlock),
  5. relays bytes both ways. The end-to-end encrypted channel lives inside those bytes and is untouched.
When the host state changes, relayed connections that no longer match the state are dropped; the phone reconnects within a
second and lands on the right backend. Cloudflare and this relay are never the security boundary.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
from typing import Callable

log = logging.getLogger(__name__)
HEAD_LIMIT = 16 * 1024
STRIP = {"cf-connecting-ip", "x-rl-client-ip", "x-forwarded-for", "x-real-ip", "forwarded", "true-client-ip"}
MAX_CONNECTIONS = 64


def rewrite_head(head: bytes, peer_ip: str, trust_cf: bool) -> tuple[bytes, str, bool]:
    """Returns (new head incl. terminating CRLFCRLF, client ip, is_websocket_upgrade). Raises ValueError when malformed."""
    text = head[:-4].decode("latin-1")
    lines = text.split("\r\n")
    if len(lines) < 1 or len(lines[0].split(" ")) != 3 or not lines[0].split(" ")[2].startswith("HTTP/1."):
        raise ValueError("not an HTTP/1.x request")
    headers: list[tuple[str, str]] = []
    for ln in lines[1:]:
        name, sep, value = ln.partition(":")
        if not sep or not name or name != name.strip():
            raise ValueError("bad header line")
        headers.append((name, value.strip()))
    ip = peer_ip
    if trust_cf:
        for n, v in headers:
            if n.lower() == "cf-connecting-ip":
                try:
                    ip = str(ipaddress.ip_address(v))
                except ValueError:
                    pass
                break
    is_ws = any(n.lower() == "upgrade" and v.lower() == "websocket" for n, v in headers)
    kept = [(n, v) for n, v in headers if n.lower() not in STRIP and (is_ws or n.lower() != "connection")]
    kept.append(("X-RL-Client-IP", ip))
    if not is_ws:
        kept.append(("Connection", "close"))
    out = lines[0] + "\r\n" + "".join(f"{n}: {v}\r\n" for n, v in kept) + "\r\n"
    return out.encode("latin-1"), ip, is_ws


class FrontDoor:
    def __init__(self, identity, route: Callable[[], tuple[str, int, str]], *, port: int, loopback_port: int) -> None:
        self.identity, self.route, self.port, self.loopback_port = identity, route, port, loopback_port
        self._servers: list[asyncio.AbstractServer] = []
        self._conns: set[tuple[str, asyncio.StreamWriter, asyncio.StreamWriter]] = set()
        self.errors: list[str] = []

    async def start(self, tls: bool = True) -> None:
        if tls:
            try:
                self._servers.append(await asyncio.start_server(
                    lambda r, w: self._handle(r, w, trust_cf=False), None, self.port, limit=HEAD_LIMIT * 4,
                    ssl=self.identity.ssl_context(), ssl_handshake_timeout=10))
                log.info("front door listening (TLS) on port %d", self.port)
            except OSError as e:
                self.errors.append(f"Cannot listen on port {self.port}: {e}")
                log.error("%s", self.errors[-1])
        try:
            self._servers.append(await asyncio.start_server(
                lambda r, w: self._handle(r, w, trust_cf=True), "127.0.0.1", self.loopback_port, limit=HEAD_LIMIT * 4))
        except OSError as e:
            self.errors.append(f"Cannot listen on loopback port {self.loopback_port}: {e}")
            log.error("%s", self.errors[-1])

    async def stop(self) -> None:
        for s in self._servers:
            s.close()
        self.drop(None)
        for s in self._servers:
            try:
                await asyncio.wait_for(s.wait_closed(), 2)
            except Exception:
                pass

    def drop(self, kind: str | None) -> int:
        """Abort relayed connections to the given backend kind (None = all). The phone sees a closed socket and reconnects."""
        n = 0
        for k, cw, bw in list(self._conns):
            if kind is None or k == kind:
                for w in (cw, bw):
                    try:
                        w.transport.abort()
                    except Exception:
                        pass
                n += 1
        return n

    def count(self, kind: str | None = None) -> int:
        return sum(1 for k, _, _ in self._conns if kind is None or k == kind)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, trust_cf: bool) -> None:
        peer = writer.get_extra_info("peername")
        peer_ip = peer[0] if peer else "?"
        bw: asyncio.StreamWriter | None = None
        entry = None
        try:
            if len(self._conns) >= MAX_CONNECTIONS:
                return await self._reply(writer, 503, "busy")
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
                new_head, _ip, _ws = rewrite_head(head, peer_ip, trust_cf)
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ValueError, ConnectionError):
                return await self._reply(writer, 400, "bad request")
            host, bport, kind = self.route()
            try:
                br, bw = await asyncio.wait_for(asyncio.open_connection(host, bport), 3)
            except (OSError, asyncio.TimeoutError):
                log.info("front door: %s backend on port %d is not answering", kind, bport)
                return await self._reply(writer, 503, "backend unavailable")
            entry = (kind, writer, bw)
            self._conns.add(entry)
            bw.write(new_head)  # bytes after the head stay in `reader` and are relayed by _pump
            await bw.drain()
            await asyncio.gather(self._pump(reader, bw), self._pump(br, writer), return_exceptions=True)
        except Exception:
            log.debug("front door connection error", exc_info=True)
        finally:
            if entry:
                self._conns.discard(entry)
            for w in (writer, bw):
                if w is not None:
                    try:
                        w.close()
                    except Exception:
                        pass

    @staticmethod
    async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while True:
                data = await src.read(65536)
                if not data:
                    break
                dst.write(data)
                await dst.drain()
        except (ConnectionError, asyncio.CancelledError, OSError):
            pass
        finally:
            try:
                dst.close()
            except Exception:
                pass

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, code: int, text: str) -> None:
        try:
            writer.write(f"HTTP/1.1 {code} {text}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
        except Exception:
            pass
