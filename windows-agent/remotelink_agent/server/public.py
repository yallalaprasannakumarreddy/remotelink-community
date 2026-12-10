"""Phone-facing endpoint. Exactly two routes: /ws (encrypted control channel) and /health (liveness, no data).

Connection lifecycle: WebSocket -> signed-ECDH handshake (security/channel.py) -> auth.login | auth.refresh
inside the encrypted channel -> control messages. Nothing else is processed before authentication."""
from __future__ import annotations

import asyncio
import json
import logging
import time

from aiohttp import WSMsgType, web

from ..control import ActionError, telemetry
from ..security import channel as ch
from ..security.accounts import AuthError, AuthResult
from ..stream.manager import ScreenManager

log = logging.getLogger(__name__)
HANDSHAKE_TIMEOUT, AUTH_TIMEOUT, IDLE_TIMEOUT = 10.0, 15.0, 45.0


class Closed(Exception):
    pass


def client_ip(request: web.Request, behind_frontdoor: bool = False) -> str:
    """Address used for rate limiting and logs.
    * behind the RemoteLink service's front door: that relay strips every client-supplied address header and sets
      X-RL-Client-IP itself, so only that header is trusted (and only on loopback);
    * standalone agent: a loopback peer is cloudflared running on this PC -> trust its CF-Connecting-IP header.
    X-RL-Client-IP is never honoured in standalone mode (Cloudflare would pass an attacker's copy through)."""
    peer = request.transport.get_extra_info("peername") if request.transport else None
    ip = peer[0] if peer else "?"
    if ip in ("127.0.0.1", "::1"):
        if behind_frontdoor:
            return request.headers.get("X-RL-Client-IP", ip)
        return request.headers.get("CF-Connecting-IP", ip)
    return ip


class PhoneSession:
    def __init__(self, agent, ws: web.WebSocketResponse, ip: str) -> None:
        self.agent, self.ws, self.ip = agent, ws, ip
        self.chan: ch.Channel | None = None
        self.authed = False
        self.device_id = ""
        self.device_name = ""
        self.expires_at = 0.0
        self.connected_at = time.time()
        self.last_rx = time.monotonic()
        self.rtt_ms: float | None = None
        self.phone_state: dict = {}
        self.screen = ScreenManager(self, agent)
        self._send_lock = asyncio.Lock()
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 1
        self._tasks: set[asyncio.Task] = set()

    # ---- sending --------------------------------------------------------------------------
    async def _send_raw(self, kind: int, data: bytes) -> bool:
        if self.ws.closed or self.chan is None:
            return False
        async with self._send_lock:  # seal+send must stay in order (strictly increasing counters)
            try:
                await self.ws.send_bytes(self.chan.seal(kind, data))
                return True
            except (ConnectionError, RuntimeError):
                return False

    async def send(self, msg: dict) -> bool:
        return await self._send_raw(ch.KIND_JSON, json.dumps(msg, separators=(",", ":")).encode())

    async def send_binary(self, payload: bytes) -> bool:
        return await self._send_raw(ch.KIND_BIN, payload)

    async def respond(self, rid, ok: bool, data: dict | None = None, err: str | None = None, message: str = "") -> None:
        if rid is not None:
            await self.send({"t": "res", "id": rid, "ok": ok, "data": data or {}, "err": err, "msg": message})

    async def request(self, t: str, timeout: float = 10.0, **data) -> dict:
        """Laptop -> phone request (used by the local viewer). Raises ActionError / asyncio.TimeoutError."""
        if not self.authed or self.ws.closed:
            raise ActionError("phone_offline")
        rid = self._next_id
        self._next_id += 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self.send({"t": t, "id": rid, **data})
            res = await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)
        if not res.get("ok"):
            raise ActionError(res.get("err") or "failed", res.get("msg") or "")
        return res.get("data") or {}

    def resolve(self, msg: dict) -> None:
        fut = self._pending.get(msg.get("id"))
        if fut and not fut.done():
            fut.set_result(msg)

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.ws.closed:
            try:
                await self.ws.close(code=code, message=reason.encode()[:100])
            except Exception:
                pass

    # ---- receiving --------------------------------------------------------------------------
    async def _recv(self, timeout: float | None = None) -> tuple[int, bytes]:
        msg = await (asyncio.wait_for(self.ws.receive(), timeout) if timeout else self.ws.receive())
        if msg.type == WSMsgType.BINARY and self.chan is not None:
            self.last_rx = time.monotonic()
            return self.chan.open(msg.data)
        if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED, WSMsgType.ERROR):
            raise Closed()
        raise ch.ChannelError("unexpected frame type")

    async def _handshake(self) -> None:
        msg = await asyncio.wait_for(self.ws.receive(), HANDSHAKE_TIMEOUT)
        if msg.type != WSMsgType.TEXT or len(msg.data) > 2048:
            raise ch.ChannelError("expected hello")
        reply, self.chan = ch.server_handshake(self.agent.identity, json.loads(msg.data))
        await self.ws.send_str(json.dumps(reply))

    def _payload(self, r: AuthResult) -> dict:
        return {"device_id": r.device_id, "access": r.access, "refresh": r.refresh,
                "expires_in": max(1, int(r.access_exp - time.time())), "refresh_expires": int(r.refresh_exp)}

    async def _authenticate(self) -> None:
        kind, pt = await self._recv(AUTH_TIMEOUT)
        m = json.loads(pt) if kind == ch.KIND_JSON else {}
        auth = self.agent.auth
        try:
            if m.get("t") == "auth.login":
                res = await asyncio.to_thread(auth.login, str(m.get("username", "")), str(m.get("password", "")),
                                              m.get("device") or {}, self.ip)
            elif m.get("t") == "auth.refresh":
                res = await asyncio.to_thread(auth.refresh, m.get("refresh"), str(m.get("device_id", "")), self.ip)
            else:
                raise AuthError("auth_required", "Authenticate first")
        except AuthError as e:
            await self.send({"t": "auth.fail", "reason": e.code, "message": e.message, "retry_after": round(e.retry_after)})
            raise
        self.device_id, self.device_name, self.expires_at, self.authed = res.device_id, res.device_name, res.access_exp, True
        await self.send({"t": "auth.ok", **self._payload(res), "host": self.agent.host_info()})
        log.info("phone '%s' authenticated from %s", self.device_name, self.ip)

    async def renew(self, m: dict) -> None:
        """In-session token rotation (the phone does this every few minutes)."""
        try:
            res = await asyncio.to_thread(self.agent.auth.refresh, m.get("refresh"), self.device_id, self.ip)
        except AuthError as e:
            await self.send({"t": "auth.fail", "reason": e.code, "message": e.message, "retry_after": 0})
            await self.close(4401, "re-authentication failed")
            return
        self.expires_at = res.access_exp
        await self.send({"t": "auth.ok", **self._payload(res)})

    # ---- main loop ------------------------------------------------------------------------------
    async def run(self) -> None:
        bg: list[asyncio.Task] = []
        try:
            await self._handshake()
            await self._authenticate()
            self.agent.attach_session(self)
            bg = [asyncio.create_task(self._watchdog()), asyncio.create_task(self._status_loop())]
            while True:
                kind, pt = await self._recv()
                if kind == ch.KIND_JSON:
                    await self.agent.dispatcher.handle(self, json.loads(pt))
                else:
                    await self.agent.dispatcher.handle_binary(self, pt)
        except (Closed, asyncio.CancelledError):
            pass
        except asyncio.TimeoutError:
            log.info("session from %s timed out", self.ip)
        except (ch.ChannelError, AuthError, json.JSONDecodeError, ValueError) as e:
            log.info("session from %s ended: %s", self.ip, e)
        except Exception:
            log.exception("session error")
        finally:
            for t in bg:
                t.cancel()
            for t in list(self._tasks):
                t.cancel()
            for fut in self._pending.values():
                if not fut.done():
                    fut.cancel()
            try:
                await self.screen.stop()
            except Exception:
                log.exception("screen stop")
            self.agent.input.release_all()
            self.agent.detach_session(self)
            await self.close()
            if self.authed:
                log.info("phone '%s' disconnected", self.device_name)

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(5)
            if time.monotonic() - self.last_rx > IDLE_TIMEOUT:
                return await self.close(4408, "idle timeout")
            if time.time() > self.expires_at + 30:
                return await self.close(4401, "session expired")
            if not self.agent.auth.device_valid(self.device_id):
                return await self.close(4403, "device revoked")

    async def _status_loop(self) -> None:
        while True:
            await self.send({"t": "host.status", **telemetry.snapshot()})
            await asyncio.sleep(2 if self.screen.active else 6)


def make_public_app(agent) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=8 * 1024 * 1024, compress=False)
        await ws.prepare(request)
        await PhoneSession(agent, ws, client_ip(request, getattr(agent, "behind_frontdoor", False))).run()
        return ws

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "app": "RemoteLink"})

    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/health", health)
    return app
