"""Local viewer for the laptop -> phone direction. Served on 127.0.0.1 only and protected by a per-launch random
token plus Host/Origin checks (blocks other web pages / DNS-rebinding). It relays between the browser tab and the
phone's encrypted session; the phone decides whether it accepts each command."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
import webbrowser
from pathlib import Path

from aiohttp import WSMsgType, web

from ..control import ActionError

log = logging.getLogger(__name__)
UI_DIR = Path(__file__).parent / "ui"
STATIC = {"viewer.js": "application/javascript", "viewer.css": "text/css"}
SLOW = {"ph.screenshot": 20, "ph.app.list": 20, "ph.notif.list": 15}


class LocalUI:
    def __init__(self, agent) -> None:
        self.a = agent
        self.token = secrets.token_urlsafe(32)
        self.clients: set[web.WebSocketResponse] = set()
        self._busy: set[web.WebSocketResponse] = set()
        self.runner: web.AppRunner | None = None

    @property
    def port(self) -> int:
        return self.a.cfg.get().local_ui_port

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def open_browser(self) -> None:
        webbrowser.open(self.url())

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/static/{name}", self._static)
        app.router.add_get("/ws", self._ws)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port).start()

    async def stop(self) -> None:
        for ws in list(self.clients):
            await ws.close()
        if self.runner:
            await self.runner.cleanup()

    # ---- request guards ------------------------------------------------------------------------------
    def _host_ok(self, r: web.Request) -> bool:
        return r.headers.get("Host", "") in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def _token_ok(self, r: web.Request) -> bool:
        return hmac.compare_digest(r.query.get("t", ""), self.token)

    def _origin_ok(self, r: web.Request) -> bool:
        o = r.headers.get("Origin")
        return o in (None, f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}")

    async def _index(self, r: web.Request) -> web.StreamResponse:
        if not (self._host_ok(r) and self._token_ok(r)):
            raise web.HTTPForbidden()
        return web.FileResponse(UI_DIR / "viewer.html", headers={"Cache-Control": "no-store"})

    async def _static(self, r: web.Request) -> web.StreamResponse:
        name = r.match_info["name"]
        if not self._host_ok(r) or name not in STATIC:
            raise web.HTTPNotFound()
        return web.FileResponse(UI_DIR / name, headers={"Content-Type": STATIC[name], "Cache-Control": "no-store"})

    # ---- websocket to the browser tab ---------------------------------------------------------------------
    def state(self) -> dict:
        s = self.a.phone
        return {"phone_online": s is not None, "device": s.device_name if s else "", "rtt": s.rtt_ms if s else None,
                "allowed": self.a.cfg.get().allow_phone_control and self.a.cfg.get().remote_control_enabled,
                "phone_state": s.phone_state if s else {}}

    async def _ws(self, r: web.Request) -> web.WebSocketResponse:
        if not (self._host_ok(r) and self._token_ok(r) and self._origin_ok(r)):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=2 * 1024 * 1024)
        await ws.prepare(r)
        self.clients.add(ws)
        await ws.send_json({"t": "ui.state", **self.state()})
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        asyncio.create_task(self._handle(ws, json.loads(msg.data)))
                    except json.JSONDecodeError:
                        pass
        finally:
            self.clients.discard(ws)
            self._busy.discard(ws)
        return ws

    async def _handle(self, ws: web.WebSocketResponse, m: dict) -> None:
        t, rid = m.get("t"), m.get("id")

        async def reply(ok: bool, data=None, err: str | None = None, msg: str = "") -> None:
            if rid is not None and not ws.closed:
                await ws.send_json({"t": "res", "id": rid, "ok": ok, "data": data or {}, "err": err, "msg": msg})

        if t == "ui.state":
            return await reply(True, self.state())
        if not isinstance(t, str) or not t.startswith("ph."):
            return await reply(False, err="unknown_type")
        cfg = self.a.cfg.get()
        if not (cfg.remote_control_enabled and cfg.allow_phone_control):
            return await reply(False, err="disabled_on_laptop", msg="Phone control is turned off in the laptop settings")
        s = self.a.phone
        if s is None:
            return await reply(False, err="phone_offline", msg="The phone is not connected")
        fields = {k: v for k, v in m.items() if k not in ("t", "id")}
        try:
            await reply(True, await s.request(t, timeout=SLOW.get(t, 10), **fields))
        except asyncio.TimeoutError:
            await reply(False, err="timeout", msg="The phone did not answer in time")
        except ActionError as e:
            await reply(False, err=e.code, msg=e.message)
        except Exception as e:
            log.exception("viewer request failed")
            await reply(False, err="internal_error", msg=type(e).__name__)

    # ---- phone -> browser ---------------------------------------------------------------------------------------
    async def on_phone_message(self, s, m: dict) -> None:
        if m.get("t") == "ph.status":
            s.phone_state = {k: v for k, v in m.items() if k != "t"}
        await self._broadcast_json(m)

    async def on_phone_frame(self, payload: bytes) -> None:
        for ws in list(self.clients):
            if ws.closed or ws in self._busy:  # drop frames for a slow tab instead of queueing
                continue
            self._busy.add(ws)
            try:
                await ws.send_bytes(payload)
            except Exception:
                pass
            finally:
                self._busy.discard(ws)

    async def notify_phone_state(self) -> None:
        await self._broadcast_json({"t": "ui.state", **self.state()})

    async def _broadcast_json(self, m: dict) -> None:
        for ws in list(self.clients):
            if not ws.closed:
                try:
                    await ws.send_json(m)
                except Exception:
                    pass
