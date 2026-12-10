"""End-to-end tests of the phone-facing server using the reference Python client (no Windows needed)."""
import asyncio
import json
import socket
import struct

import aiohttp
import pytest
from aiohttp import WSMsgType

from remotelink_agent.app import AgentApp
from remotelink_agent.config import ConfigStore
from remotelink_agent.security import channel as ch
from remotelink_agent.security.passwords import hash_password
from remotelink_agent.security.secure_store import SecureStore
from remotelink_agent.stream import capture

PASSWORD = "test-only-password"
DEVICE = {"id": "device-test-0001", "name": "Test phone", "model": "pytest"}


class FakeBackend:
    def __init__(self):
        self.calls, self.pos = [], (100, 100)

    def virtual_rect(self): return (0, 0, 1280, 720)
    def cursor_pos(self): return self.pos
    def move_abs(self, x, y): self.pos = (x, y); self.calls.append(("move", x, y))
    def button(self, n, d): self.calls.append(("btn", n, d))
    def wheel(self, dx, dy): self.calls.append(("wheel", dx, dy))
    def key(self, vk, d): self.calls.append(("key", vk, d))
    def unicode(self, u, d): self.calls.append(("uni", u, d))
    def vk_for_char(self, c): return (ord(c.upper()), c.isupper())
    def cursor_state(self): return True, "arrow"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    def __init__(self, port):
        self.port, self.http, self.ws, self.chan, self.ident = port, None, None, None, None

    async def connect(self, pinned=None):
        self.http = aiohttp.ClientSession()
        self.ws = await self.http.ws_connect(f"http://127.0.0.1:{self.port}/ws")
        hs = ch.ClientHandshake(pinned)
        await self.ws.send_str(json.dumps(hs.hello()))
        self.chan, self.ident = hs.finish(json.loads((await self.ws.receive()).data))

    async def send(self, msg):
        await self.ws.send_bytes(self.chan.seal(ch.KIND_JSON, json.dumps(msg).encode()))

    async def recv(self, timeout=6):
        m = await asyncio.wait_for(self.ws.receive(), timeout)
        if m.type != WSMsgType.BINARY:
            return None, m.type
        kind, pt = self.chan.open(m.data)
        return kind, (json.loads(pt) if kind == ch.KIND_JSON else pt)

    async def until(self, pred, timeout=8):
        end = asyncio.get_event_loop().time() + timeout
        while True:
            kind, obj = await self.recv(max(0.1, end - asyncio.get_event_loop().time()))
            if kind is None:
                raise AssertionError(f"closed: {obj}")
            if pred(kind, obj):
                return obj

    async def login(self, password=PASSWORD):
        await self.send({"t": "auth.login", "username": "test-user", "password": password, "device": DEVICE})
        return await self.until(lambda k, o: k == 1 and o.get("t") in ("auth.ok", "auth.fail"))

    async def request(self, t, **kw):
        rid = id(kw) % 100000 + 1
        await self.send({"t": t, "id": rid, **kw})
        return await self.until(lambda k, o: k == 1 and o.get("t") == "res" and o.get("id") == rid)

    async def close(self):
        await self.ws.close()
        await self.http.close()


async def make_agent(monkeypatch, tmp_path, **cfg_changes):
    monkeypatch.setattr("remotelink_agent.security.accounts.hash_password", lambda p, cost=4: hash_password(p, 4))
    cfg = ConfigStore(tmp_path / "config.json")
    cfg.update(port=free_port(), loopback_port=free_port(), local_ui_port=free_port(), ice_servers=[], **cfg_changes)
    backend = FakeBackend()
    # Tests must not inherit the machine-scope marker from an installed agent on the developer's PC.
    app = AgentApp(cfg, SecureStore(memory=True), backend, lambda: capture.SyntheticSource(640, 360), service_mode=False)
    app.auth.create_account("test-user", PASSWORD)
    await app.start(tls=False, network=False)
    return app, backend, cfg.get().loopback_port


def run(coro):
    return asyncio.run(coro)


def test_login_input_and_validation(monkeypatch, tmp_path):
    async def go():
        app, be, port = await make_agent(monkeypatch, tmp_path)
        try:
            c = Client(port)
            await c.connect()
            assert c.ident == app.identity.spki_der
            ok = await c.login()
            assert ok["t"] == "auth.ok" and ok["host"]["fingerprint"] == app.identity.fingerprint and ok["refresh"]
            await c.send({"t": "ping", "ts": 5})
            assert (await c.until(lambda k, o: o.get("t") == "pong"))["ts"] == 5
            await c.send({"t": "in.move", "dx": 10, "dy": -5})
            await c.send({"t": "in.click", "b": "left", "n": 2})
            await c.send({"t": "in.text", "s": "Hi\n"})
            await c.send({"t": "in.chord", "mods": ["ctrl"], "ch": "c"})
            await c.send({"t": "in.key", "vk": 9999, "d": True})  # rejected silently
            await c.send({"t": "in.wheel", "dy": -1})
            await asyncio.sleep(0.3)
            assert ("move", 110, 95) in be.calls
            assert be.calls.count(("btn", "left", True)) == 2
            assert ("uni", ord("H"), True) in be.calls and ("key", 0x0D, True) in be.calls
            assert ("key", 0x11, True) in be.calls and ("key", ord("C"), True) in be.calls and ("key", 0x11, False) in be.calls
            assert ("wheel", 0, -120) in be.calls
            assert not any(c_[0] == "key" and c_[1] == 9999 for c_ in be.calls)
            r = await c.request("sys.shutdown")  # needs confirm
            assert r["ok"] is False and r["err"] == "confirm_required"
            r = await c.request("nope.nothing")
            assert r["err"] == "unknown_type"
            # closing releases anything still held
            await c.send({"t": "in.btn", "b": "left", "d": True})
            await c.send({"t": "in.key", "vk": 0x10, "d": True})
            await asyncio.sleep(0.1)
            await c.close()
            await asyncio.sleep(0.3)
            assert ("btn", "left", False) in be.calls[-4:] and ("key", 0x10, False) in be.calls[-4:]
            assert app.phone is None
        finally:
            await app.stop()
    run(go())


def test_auth_failures_and_gating(monkeypatch, tmp_path):
    async def go():
        app, be, port = await make_agent(monkeypatch, tmp_path)
        try:
            c = Client(port)
            await c.connect()
            bad = await c.login("wrong-password")
            assert bad["t"] == "auth.fail" and bad["reason"] == "bad_credentials"
            await c.close()
            # control message before authentication -> connection dropped, nothing executed
            c = Client(port)
            await c.connect()
            await c.send({"t": "in.click", "b": "left"})
            kind, obj = await c.recv()
            assert kind == 1 and obj["t"] == "auth.fail" and obj["reason"] == "auth_required"
            kind, obj = await c.recv()
            assert kind is None  # then the server hangs up
            assert not be.calls
            await c.http.close()
            # wrong pinned identity -> client refuses to continue
            other = ch.ClientHandshake(pinned_spki=b"\x00" * 91)
            http = aiohttp.ClientSession()
            ws = await http.ws_connect(f"http://127.0.0.1:{port}/ws")
            await ws.send_str(json.dumps(other.hello()))
            with pytest.raises(ch.ChannelError):
                other.finish(json.loads((await ws.receive()).data))
            await http.close()
            # paused / disabled flags
            c = Client(port)
            await c.connect()
            await c.login()
            app.cfg.update(allow_input=False)
            await c.send({"t": "in.click", "b": "left"})
            r = await c.request("app.windows")
            assert r["ok"] is True or r["err"] != "disabled_on_laptop"
            app.cfg.update(allow_apps=False)
            r = await c.request("app.windows")
            assert r["err"] == "disabled_on_laptop"
            app.cfg.update(remote_control_enabled=False)
            r = await c.request("sys.info")
            assert r["err"] == "remote_control_disabled"
            await asyncio.sleep(0.1)
            assert not be.calls
            await c.close()
        finally:
            await app.stop()
    run(go())


def test_refresh_rotation_and_single_session(monkeypatch, tmp_path):
    async def go():
        app, be, port = await make_agent(monkeypatch, tmp_path)
        try:
            a = Client(port)
            await a.connect()
            ok = await a.login()
            await a.send({"t": "auth.refresh", "refresh": ok["refresh"]})
            ok2 = await a.until(lambda k, o: o.get("t") == "auth.ok" and o["refresh"] != ok["refresh"])
            b = Client(port)
            await b.connect()
            await b.send({"t": "auth.refresh", "refresh": ok2["refresh"], "device_id": DEVICE["id"]})
            ok3 = await b.until(lambda k, o: o.get("t") in ("auth.ok", "auth.fail"))
            assert ok3["t"] == "auth.ok"
            m = await a.recv()  # the first session is replaced
            while m[0] is not None:
                m = await a.recv()
            await b.close()
            await a.http.close()
        finally:
            await app.stop()
    run(go())


def test_ws_video_stream_and_adaptive_stats(monkeypatch, tmp_path):
    async def go():
        app, be, port = await make_agent(monkeypatch, tmp_path)
        try:
            c = Client(port)
            await c.connect()
            await c.login()
            r = await c.request("screen.start", mode="ws", preset="balanced")
            assert r["ok"] and r["data"]["transport"] == "ws" and "offer" not in r["data"]
            frames = []
            while len(frames) < 5:
                kind, obj = await c.recv()
                if kind == ch.KIND_BIN:
                    frames.append(obj)
            t, seq, w, h = struct.unpack(">BIHH", frames[0][:9])
            assert t == 0x10 and w > 0 and h > 0 and frames[0][9:11] == b"\xff\xd8"  # JPEG SOI
            stats = await c.until(lambda k, o: k == 1 and o.get("t") == "screen.stats", 5)
            assert stats["transport"] == "ws"
            r = await c.request("screen.config", preset="data_saver", viewport=[0.25, 0.25, 0.5, 0.5])
            assert r["ok"]
            r = await c.request("screen.stop")
            assert r["ok"] and not app.phone.screen.active
            await c.close()
        finally:
            await app.stop()
    run(go())


def test_webrtc_video_and_fallback(monkeypatch, tmp_path):
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
    monkeypatch.setattr("remotelink_agent.stream.manager.RTC_CONNECT_TIMEOUT", 2.0)

    async def go():
        app, be, port = await make_agent(monkeypatch, tmp_path)
        try:
            c = Client(port)
            await c.connect()
            await c.login()
            # 1) WebRTC works: act as a phone-like receiver
            r = await c.request("screen.start", mode="auto", preset="balanced")
            assert r["ok"] and r["data"]["transport"] == "webrtc" and "m=video" in r["data"]["offer"]
            pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))  # no STUN: sandbox has no internet
            got = asyncio.get_event_loop().create_future()

            @pc.on("track")
            def on_track(track):
                async def consume():
                    n = 0
                    while n < 8:
                        f = await track.recv()
                        n += 1
                    got.set_result((f.width, f.height))
                asyncio.ensure_future(consume())

            await pc.setRemoteDescription(RTCSessionDescription(sdp=r["data"]["offer"], type="offer"))
            await pc.setLocalDescription(await pc.createAnswer())
            await c.send({"t": "rtc.answer", "sdp": pc.localDescription.sdp})
            w, h = await asyncio.wait_for(got, 20)
            assert w > 0 and h > 0
            await pc.close()
            await c.request("screen.stop")
            # 2) WebRTC never connects (no answer) -> automatic WSS fallback
            r = await c.request("screen.start", mode="auto")
            assert r["data"]["transport"] == "webrtc"
            msg = await c.until(lambda k, o: k == 1 and o.get("t") == "screen.transport", 10)
            assert msg["transport"] == "ws"
            frame = await c.until(lambda k, o: k == ch.KIND_BIN, 10)
            assert frame[:1] == b"\x10"
            await c.close()
        finally:
            await app.stop()
    run(go())


def test_local_execute_and_catalog(monkeypatch, tmp_path):
    """The future AI layer talks to the same validated command surface, with no phone session."""
    async def go():
        app, be, port = await make_agent(monkeypatch, tmp_path)
        try:
            names = {c["name"] for c in app.dispatcher.catalog()}
            assert {"in.click", "sys.volume.set", "app.launch", "sys.shutdown"} <= names and "screen.start" not in names
            assert next(c for c in app.dispatcher.catalog() if c["name"] == "sys.shutdown")["needs_confirm"]
            await app.dispatcher.execute("in.move", {"dx": 5, "dy": 5}, actor="test-ai")
            assert ("move", 105, 105) in be.calls
            with pytest.raises(Exception) as e:
                await app.dispatcher.execute("sys.shutdown", {}, actor="test-ai")  # still needs confirm=true
            assert "confirm" in str(e.value)
            app.cfg.update(allow_input=False)
            with pytest.raises(Exception):
                await app.dispatcher.execute("in.move", {"dx": 1, "dy": 1})
        finally:
            await app.stop()
    run(go())
