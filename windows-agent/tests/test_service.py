"""Service layer: state machine, unlock broker (ticket lifecycle + the credential-provider protocol), the front door's
header hardening and routing, and the gatekeeper's unlock flow - exercised with the real reference client over a real
WebSocket, with the Windows-only pieces (LSA vault, LogonUser, named pipes) replaced by their development backends."""
import asyncio
import json
import os
import socket
import threading
import time

import aiohttp
import pytest
from aiohttp import WSMsgType, web

from remotelink_agent.config import ConfigStore
from remotelink_agent.security import channel as ch
from remotelink_agent.security.passwords import hash_password
from remotelink_agent.security.secure_store import SecureStore
from remotelink_agent.service import broker as brk, ipc, state as st
from remotelink_agent.service.frontdoor import FrontDoor, rewrite_head
from remotelink_agent.service.host import ServiceHost, ThreadedHost
from remotelink_agent.service.ipc import Peer
from remotelink_agent.service.vault import CredentialVault, FileBackend

PASSWORD = "test-only-password"
DEVICE = {"id": "device-test-0001", "name": "Test phone", "model": "pytest"}
SYSTEM = Peer(4, ipc.SYSTEM_SID, r"C:\Windows\System32\LogonUI.exe")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def current_sid():
    if os.name == "nt":
        import win32api
        import win32con
        import win32security
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            return win32security.ConvertSidToStringSid(sid)
        finally:
            win32api.CloseHandle(token)
    return str(os.getuid())


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------------------------------------ state machine
def test_state_machine_transitions_and_unlock_flag():
    s = st.HostState()
    s.set_vault(True)
    assert s.state == st.STARTING  # session exists, unlocked, but no agent yet: NOT "ready"
    s.set_agent(True, locked=False)
    assert s.snapshot()["state"] == st.READY and s.snapshot()["can_control"] and not s.snapshot()["can_unlock"]
    s.on_session_event("lock")
    snap = s.snapshot()
    assert snap["state"] == st.LOCKED and snap["can_unlock"] and not snap["can_control"]
    s.unlock_begin()
    assert s.state == st.UNLOCKING and not s.snapshot()["can_unlock"]
    s.unlock_failed("Windows rejected the stored password")
    snap = s.snapshot()
    assert snap["state"] == st.UNLOCK_FAILED and "rejected" in snap["detail"] and snap["can_unlock"]
    s.on_session_event("unlock")  # user typed the password at the laptop
    assert s.state == st.READY and s.snapshot()["detail"] == ""
    s.on_power_event("suspend")
    assert s.state == st.SLEEPING
    s.on_power_event("resume")
    assert s.state == st.READY
    s.on_session_event("logoff")
    assert s.state == st.SIGNED_OUT and s.snapshot()["can_unlock"]  # sign-in screen: unlock = sign in
    s.on_power_event("shutdown")
    assert s.state == st.SHUTTING_DOWN
    s2 = st.HostState()
    s2.on_power_event("restart")
    assert s2.state == st.RESTARTING


def test_state_never_says_ready_without_a_controllable_desktop():
    s = st.HostState()
    s.set_agent(True, locked=True)  # the agent's own probe says the input desktop is the secure desktop
    assert s.state == st.LOCKED
    s.set_agent(False)
    s.on_session_event("lock")
    s.on_session_event("unlock")
    assert s.state == st.STARTING and not s.snapshot()["can_control"]


def test_state_long_poll_wakes_on_change():
    s = st.HostState()
    seq = s.snapshot()["seq"]
    threading.Timer(0.15, lambda: s.on_session_event("lock")).start()
    t0 = time.time()
    snap = s.wait(seq, 5)
    assert snap["state"] == st.LOCKED and time.time() - t0 < 2


# ------------------------------------------------------------------------------------------------ KV protocol
def test_kv_codec_roundtrip_and_rejects_garbage():
    raw = ipc.kv_encode("CRED", {"user": "test-user", "domain": "", "password": "pä$$ wörd=\n=="})
    verb, f = ipc.kv_decode(raw)
    assert verb == "CRED" and f["password"] == "pä$$ wörd=\n==" and f["domain"] == ""
    for bad in (b"POLL\nx=!!!!\n", b"\xff\xfe", b"BAD VERB\n"):
        with pytest.raises(ipc.IpcError):
            ipc.kv_decode(bad)


# ------------------------------------------------------------------------------------------------ broker
def make_broker(tmp_path, validator=None, allow=True):
    state = st.HostState()
    vault = CredentialVault(FileBackend(tmp_path / "v.bin"), tmp_path / "unlock.json")
    b = brk.UnlockBroker(state, vault, lambda: allow, validator or (lambda u, d, p: (True, "")))
    return b, state, vault


def configure(b, user="test-user", pw="Wind0ws-pw!"):
    r = json.loads(b.handle_agent(Peer(1, "S-1", ""), ipc.json_encode({"t": "vault.set", "user": user, "domain": "", "password": pw})))
    assert r["ok"], r


def go_locked(state):
    state.set_agent(True, locked=False)
    state.on_session_event("lock")


def kv(b, verb, **f):
    return ipc.kv_decode(b.handle_credprov(SYSTEM, ipc.kv_encode(verb, f)))


def test_vault_rejected_by_windows_is_not_stored(tmp_path):
    b, state, vault = make_broker(tmp_path, validator=lambda u, d, p: (False, "Wrong user name or password."))
    r = json.loads(b.handle_agent(Peer(1, "S-1", ""), ipc.json_encode({"t": "vault.set", "user": "x", "domain": "", "password": "bad"})))
    assert not r["ok"] and r["err"] == "windows_rejected" and not vault.status()["configured"]
    assert not state.snapshot()["unlock_configured"]


def test_unlock_requires_setup_lock_and_permission(tmp_path):
    b, state, vault = make_broker(tmp_path)
    go_locked(state)
    with pytest.raises(brk.BrokerError) as e:
        b.request_unlock("phone")
    assert e.value.code == "unlock_not_configured"
    configure(b)
    b2, s2, _ = make_broker(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, allow=False)
    configure(b2)
    go_locked(s2)
    with pytest.raises(brk.BrokerError) as e:
        b2.request_unlock("phone")
    assert e.value.code == "unlock_disabled"
    s3 = st.HostState()
    s3.set_agent(True, locked=False)  # unlocked laptop: nothing to unlock
    b3 = brk.UnlockBroker(s3, vault, lambda: True)
    with pytest.raises(brk.BrokerError) as e:
        b3.request_unlock("phone")
    assert e.value.code == "not_locked"


def test_full_unlock_flow_with_credential_handoff_once(tmp_path):
    b, state, vault = make_broker(tmp_path)
    configure(b)
    go_locked(state)
    assert state.snapshot()["can_unlock"]
    assert kv(b, "POLL", wait="0")[0] == "IDLE"
    r = b.request_unlock("Test phone")
    assert r["status"] == "requested" and state.state == st.UNLOCKING
    verb, f = kv(b, "POLL", wait="2")
    assert verb == "UNLOCK" and len(f["ticket"]) >= 24
    ticket = f["ticket"]
    assert kv(b, "FETCH", ticket="wrong-ticket")[0] == "ERR"
    verb, cred = kv(b, "FETCH", ticket=ticket)
    assert verb == "CRED" and cred["user"] == "test-user" and cred["password"] == "Wind0ws-pw!"
    assert kv(b, "FETCH", ticket=ticket)[0] == "ERR"  # single use: a second fetch of the same ticket is refused
    assert kv(b, "POLL", wait="0")[0] == "IDLE"  # and the ticket is no longer offered to the poller
    assert state.state == st.UNLOCKING
    kv(b, "RESULT", ticket=ticket, status="00000000", substatus="00000000")  # Windows accepted
    state.on_session_event("unlock")  # Windows' own notification is what makes it READY
    assert state.state == st.READY and vault.ready()


def test_wrong_password_from_windows_stops_further_attempts(tmp_path):
    b, state, vault = make_broker(tmp_path)
    configure(b)
    go_locked(state)
    b.request_unlock("phone")
    ticket = kv(b, "POLL", wait="1")[1]["ticket"]
    kv(b, "FETCH", ticket=ticket)
    kv(b, "RESULT", ticket=ticket, status="C000006D", substatus="C000006A")  # STATUS_LOGON_FAILURE / WRONG_PASSWORD
    snap = state.snapshot()
    assert snap["state"] == st.UNLOCK_FAILED and "password" in snap["detail"].lower()
    assert not vault.ready() and not snap["can_unlock"]  # credential marked invalid: the account is protected from lockout
    with pytest.raises(brk.BrokerError) as e:
        b.request_unlock("phone")
    assert e.value.code == "unlock_credential_invalid"
    configure(b, pw="New-correct-pw!")  # re-entered at the laptop
    assert vault.ready() and state.snapshot()["can_unlock"]


def test_account_locked_out_does_not_invalidate_but_is_reported(tmp_path):
    b, state, vault = make_broker(tmp_path)
    configure(b)
    go_locked(state)
    b.request_unlock("phone")
    ticket = kv(b, "POLL", wait="1")[1]["ticket"]
    kv(b, "FETCH", ticket=ticket)
    kv(b, "RESULT", ticket=ticket, status="C000006D", substatus="C0000234")
    assert "locked out" in state.snapshot()["detail"] and vault.ready()


def test_ticket_not_picked_up_reports_missing_credential_provider(tmp_path, monkeypatch):
    b, state, _ = make_broker(tmp_path)
    configure(b)
    go_locked(state)
    now = [1000.0]
    b._clock = lambda: now[0]
    b.request_unlock("phone")
    now[0] += brk.PICKUP_DEADLINE + 1
    b.tick()
    snap = state.snapshot()
    assert snap["state"] == st.UNLOCK_FAILED and "credential provider" in snap["detail"]


def test_unlock_requests_are_rate_limited(tmp_path):
    b, state, _ = make_broker(tmp_path)
    configure(b)
    go_locked(state)
    for _ in range(brk.MAX_REQUESTS):
        b.request_unlock("phone")
        state.unlock_cancel()
    with pytest.raises(brk.BrokerError) as e:
        b.request_unlock("phone")
    assert e.value.code == "rate_limited"


def test_ticket_expires_and_stale_ticket_cannot_fetch(tmp_path):
    b, state, _ = make_broker(tmp_path)
    configure(b)
    go_locked(state)
    now = [50.0]
    b._clock = lambda: now[0]
    b.request_unlock("phone")
    ticket = kv(b, "POLL", wait="0")[1]["ticket"]
    now[0] += brk.TICKET_TTL + 1
    assert kv(b, "FETCH", ticket=ticket)[0] == "ERR"


# ------------------------------------------------------------------------------------------------ IPC peer checks
def test_ipc_server_rejects_unexpected_callers_and_serves_allowed(tmp_path, monkeypatch):
    monkeypatch.setenv("REMOTELINK_IPC_DIR", str(tmp_path / "ipc"))
    seen = []
    ok_srv = ipc.IpcServer("t-ok", lambda p, b: seen.append(p) or b"echo:" + b, allowed_sids={current_sid()})
    bad_srv = ipc.IpcServer("t-bad", lambda p, b: b"leak", allowed_sids={"S-1-5-18"})  # SYSTEM only
    img_srv = ipc.IpcServer("t-img", lambda p, b: b"leak", allowed_images=("logonui.exe",))
    for s in (ok_srv, bad_srv, img_srv):
        s.start()
    if os.name == "nt":
        import pywintypes
        import win32pipe

        # Thread start is asynchronous; a fixed sleep is flaky on slower Windows guests.
        # Wait until each server has created its first pipe instance before connecting.
        for name in ("t-ok", "t-bad", "t-img"):
            pipe = rf"\\.\pipe\{name}"
            deadline = time.monotonic() + 5
            while True:
                try:
                    win32pipe.WaitNamedPipe(pipe, 100)
                    break
                except pywintypes.error as exc:
                    if exc.winerror not in (2, 121) or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.025)
    else:
        time.sleep(0.4)
    assert ipc.call("t-ok", b"hi", 3) == b"echo:hi"
    for name in ("t-bad", "t-img"):  # connection is accepted by the OS but the server drops it without answering
        with pytest.raises(ipc.IpcError):
            ipc.call(name, b"hi", 3)
    assert bad_srv.rejected == 1 and img_srv.rejected == 1
    for s in (ok_srv, bad_srv, img_srv):
        s.stop()


# ------------------------------------------------------------------------------------------------ front door head rewriting
HEAD = (b"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: abc\r\n"
        b"CF-Connecting-IP: 6.6.6.6\r\nX-RL-Client-IP: 9.9.9.9\r\nX-Forwarded-For: 8.8.8.8\r\n\r\n")


def test_head_rewrite_strips_forged_addresses_on_direct_connections():
    new, ip, ws = rewrite_head(HEAD, "203.0.113.7", trust_cf=False)
    assert ip == "203.0.113.7" and ws
    text = new.decode()
    assert "6.6.6.6" not in text and "9.9.9.9" not in text and "8.8.8.8" not in text
    assert text.count("X-RL-Client-IP: 203.0.113.7") == 1 and "Upgrade: websocket" in text and new.endswith(b"\r\n\r\n")


def test_head_rewrite_trusts_cloudflare_header_only_on_the_tunnel_listener():
    new, ip, _ = rewrite_head(HEAD, "127.0.0.1", trust_cf=True)
    assert ip == "6.6.6.6" and "X-RL-Client-IP: 6.6.6.6" in new.decode() and "9.9.9.9" not in new.decode()
    forged, ip, _ = rewrite_head(HEAD.replace(b"CF-Connecting-IP: 6.6.6.6", b"CF-Connecting-IP: not-an-ip"), "127.0.0.1", trust_cf=True)
    assert ip == "127.0.0.1"


def test_non_upgrade_requests_are_forced_to_close_and_garbage_is_rejected():
    plain = b"GET /health HTTP/1.1\r\nHost: x\r\nConnection: keep-alive\r\nX-RL-Client-IP: 1.2.3.4\r\n\r\n"
    new, ip, ws = rewrite_head(plain, "198.51.100.2", False)
    t = new.decode()
    assert not ws and "Connection: close" in t and "keep-alive" not in t and "1.2.3.4" not in t
    for bad in (b"hello\r\n\r\n", b"GET / HTTP/1.1\r\nbroken header\r\n\r\n", b"GET /\r\n\r\n"):
        with pytest.raises(ValueError):
            rewrite_head(bad, "1.1.1.1", False)


# ------------------------------------------------------------------------------------------------ end to end via the front door
class Client:
    def __init__(self, port):
        self.port, self.http, self.ws, self.chan = port, None, None, None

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
            return {"_closed": m.type}
        kind, pt = self.chan.open(m.data)
        return json.loads(pt) if kind == ch.KIND_JSON else {"_bin": pt}

    async def wait_for(self, pred, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            m = await self.recv(max(0.2, end - time.time()))
            if pred(m):
                return m
        raise AssertionError("timeout")

    async def login(self):
        await self.send({"t": "auth.login", "username": "test-user", "password": PASSWORD, "device": DEVICE})
        return await self.wait_for(lambda m: m.get("t") in ("auth.ok", "auth.fail"))

    async def request(self, t, **kw):
        await self.send({"t": t, "id": 7, **kw})
        return await self.wait_for(lambda m: m.get("t") == "res" and m.get("id") == 7)

    async def close(self):
        if self.ws:
            await self.ws.close()
        if self.http:
            await self.http.close()


class FakeAgentBackend:
    """Stands in for the user agent: an aiohttp app with /health and /ws that identifies itself so routing is observable."""

    async def start(self, port):
        app = web.Application()

        async def health(_r):
            return web.json_response({"ok": True, "app": "RemoteLink", "backend": "agent"})

        async def ws(r):
            w = web.WebSocketResponse()
            await w.prepare(r)
            self.last_headers = dict(r.headers)
            await w.send_str(json.dumps({"backend": "agent", "ip": r.headers.get("X-RL-Client-IP")}))
            async for _ in w:
                pass
            return w
        app.router.add_get("/health", health)
        app.router.add_get("/ws", ws)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()


def make_host(monkeypatch, tmp_path, **cfg):
    monkeypatch.setattr("remotelink_agent.security.accounts.hash_password", lambda p, cost=4: hash_password(p, 4))
    c = ConfigStore(tmp_path / "config.json")
    c.update(port=free_port(), loopback_port=free_port(), local_ui_port=free_port(), agent_internal_port=free_port(),
             gatekeeper_port=free_port(), ice_servers=[], **cfg)
    store = SecureStore(tmp_path / "secrets.bin", machine=False)
    vault = CredentialVault(FileBackend(tmp_path / "v.bin"), tmp_path / "unlock.json")
    calls = []

    class Power:
        def run(self, a): calls.append(a)
        def cancel(self): calls.append("cancel")
    host = ServiceHost(c, store, vault, validator=lambda u, d, p: (True, ""), power=Power(), ipc_names=("t-broker", "t-cp"))
    host.gatekeeper.auth.create_account("test-user", PASSWORD)
    return host, c.get(), calls


def test_locked_laptop_phone_unlocks_through_gatekeeper_and_reconnects_to_agent(monkeypatch, tmp_path):
    monkeypatch.setenv("REMOTELINK_IPC_DIR", str(tmp_path / "ipc"))
    host, cfg, power = make_host(monkeypatch, tmp_path)
    configure(host.broker)
    host.state.on_session_event("lock")
    agent = FakeAgentBackend()

    async def go():
        await agent.start(cfg.agent_internal_port)
        th = ThreadedHost(host, tls=False, network=False, ipc_enabled=False).start()
        c1 = Client(cfg.loopback_port)
        await c1.connect()
        res = await c1.login()
        assert res["t"] == "auth.ok", res
        assert res["host"]["state"]["state"] == st.LOCKED and res["host"]["state"]["can_unlock"]
        m = await c1.wait_for(lambda m: m.get("t") == "host.state")
        assert m["state"] == st.LOCKED and not m["can_control"]
        denied = await c1.request("in.move", dx=5, dy=5)  # no desktop control while locked
        assert denied["err"] == "host_not_ready" and denied["data"]["state"] == st.LOCKED
        no_confirm = await c1.request("unlock.request")
        assert no_confirm["err"] == "confirm_required"
        ok = await c1.request("unlock.request", confirm=True)
        assert ok["ok"] and ok["data"]["status"] == "requested" and ok["data"]["state"] == st.UNLOCKING  # phone shows "Unlocking"

        # --- the credential provider does its part (Windows authenticates; we only simulate Windows' answer) ---
        ticket = await asyncio.to_thread(lambda: kv(host.broker, "POLL", wait="3")[1]["ticket"])
        verb, cred = await asyncio.to_thread(lambda: kv(host.broker, "FETCH", ticket=ticket))
        assert verb == "CRED" and cred["user"] == "test-user"
        await asyncio.to_thread(lambda: kv(host.broker, "RESULT", ticket=ticket, status="00000000", substatus="00000000"))
        # Windows reports the unlocked session, and the user agent is serving again
        host.state.set_agent(True, locked=False)
        host.state.on_session_event("unlock")
        closed = await c1.wait_for(lambda m: "_closed" in m, 8)  # gatekeeper session is closed -> phone reconnects by itself
        assert closed
        c2 = Client(cfg.loopback_port)
        c2.http = aiohttp.ClientSession()
        w2 = await c2.http.ws_connect(f"http://127.0.0.1:{cfg.loopback_port}/ws", headers={"CF-Connecting-IP": "5.5.5.5", "X-RL-Client-IP": "6.6.6.6"})
        first = json.loads((await w2.receive()).data)
        assert first["backend"] == "agent"  # reconnect landed on the desktop agent
        assert first["ip"] == "5.5.5.5"  # tunnel listener: Cloudflare's address is used, the forged X-RL header is not
        await w2.close()
        await c2.http.close()
        await c1.close()
        th.stop()
        await agent.runner.cleanup()

    run(go())


def test_direct_listener_ignores_forged_headers_and_agent_is_dropped_on_lock(monkeypatch, tmp_path):
    monkeypatch.setenv("REMOTELINK_IPC_DIR", str(tmp_path / "ipc"))
    host, cfg, power = make_host(monkeypatch, tmp_path)
    host.state.set_agent(True, locked=False)  # desktop ready -> routed to the agent
    agent = FakeAgentBackend()

    async def go():
        await agent.start(cfg.agent_internal_port)
        th = ThreadedHost(host, tls=False, network=False, ipc_enabled=False).start()
        async with aiohttp.ClientSession() as http:
            w = await http.ws_connect(f"http://127.0.0.1:{cfg.loopback_port}/ws")
            first = json.loads((await w.receive()).data)
            assert first["backend"] == "agent"
            r = await http.get(f"http://127.0.0.1:{cfg.loopback_port}/health")  # non-upgrade requests work and are forced to close
            assert (await r.json())["backend"] == "agent"
            host.state.on_session_event("lock")  # user locks the laptop while the phone is connected to the agent
            msg = await asyncio.wait_for(w.receive(), 6)
            assert msg.type in (WSMsgType.CLOSED, WSMsgType.CLOSE, WSMsgType.ERROR)  # connection dropped -> phone reconnects
        th.stop()
        await agent.runner.cleanup()

    run(go())


def test_gatekeeper_power_actions_need_confirm_and_permission(monkeypatch, tmp_path):
    monkeypatch.setenv("REMOTELINK_IPC_DIR", str(tmp_path / "ipc"))
    host, cfg, power = make_host(monkeypatch, tmp_path)
    host.state.on_session_event("lock")

    async def go():
        th = ThreadedHost(host, tls=False, network=False, ipc_enabled=False).start()
        c = Client(cfg.loopback_port)
        await c.connect()
        assert (await c.login())["t"] == "auth.ok"
        assert (await c.request("sys.restart"))["err"] == "confirm_required"
        r = await c.request("sys.shutdown", confirm=True)
        assert r["ok"] and r["data"]["scheduled"] == "shutdown"
        m = await c.wait_for(lambda m: m.get("t") == "host.state" and m.get("state") == st.SHUTTING_DOWN)
        assert not m["can_control"]
        await asyncio.sleep(2.2)
        assert power == ["shutdown"]
        host.cfg.update(allow_power=False)
        assert (await c.request("sys.restart", confirm=True))["err"] == "disabled_on_laptop"
        await c.close()
        th.stop()

    run(go())


def test_gatekeeper_refuses_unauthenticated_and_wrong_password(monkeypatch, tmp_path):
    monkeypatch.setenv("REMOTELINK_IPC_DIR", str(tmp_path / "ipc"))
    host, cfg, _ = make_host(monkeypatch, tmp_path)
    host.state.on_session_event("lock")

    async def go():
        th = ThreadedHost(host, tls=False, network=False, ipc_enabled=False).start()
        c = Client(cfg.loopback_port)
        await c.connect()
        await c.send({"t": "unlock.request", "id": 1, "confirm": True})  # before authenticating
        m = await c.recv()
        assert m["t"] == "auth.fail" and m["reason"] == "auth_required"
        await c.close()
        c = Client(cfg.loopback_port)
        await c.connect()
        await c.send({"t": "auth.login", "username": "test-user", "password": "wrong-wrong-wrong", "device": DEVICE})
        assert (await c.wait_for(lambda m: m.get("t") == "auth.fail"))["reason"] == "bad_credentials"
        await c.close()
        th.stop()

    run(go())


# ------------------------------------------------------------------------------------------------ real agent behind the service
def test_real_agent_registers_over_ipc_and_phone_reaches_it_through_the_front_door(monkeypatch, tmp_path):
    from remotelink_agent.app import AgentApp
    from remotelink_agent.service.client import ServiceClient
    from remotelink_agent.stream import capture
    from tests.test_server import FakeBackend

    monkeypatch.setenv("REMOTELINK_IPC_DIR", str(tmp_path / "ipc"))
    host, cfg, _ = make_host(monkeypatch, tmp_path)
    locked = {"v": False}
    client = ServiceClient("t-broker", locked_probe=lambda: locked["v"], interval=0.2)
    agent_cfg = ConfigStore(tmp_path / "config.json")  # the SAME shared config file the service uses
    agent = AgentApp(agent_cfg, host.store, FakeBackend(), lambda: capture.SyntheticSource(320, 180),
                     service_mode=True, service_client=client)

    async def go():
        th = ThreadedHost(host, tls=False, network=False, ipc_enabled=True).start()
        await agent.start(tls=False, network=False)
        for _ in range(60):
            if host.state.snapshot()["state"] == st.READY:
                break
            await asyncio.sleep(0.1)
        assert host.state.snapshot()["state"] == st.READY, host.state.snapshot()
        c = Client(cfg.loopback_port)  # tunnel-origin listener -> front door -> agent
        await c.connect()
        res = await c.login()
        assert res["t"] == "auth.ok" and res["host"]["state"]["state"] == "ready"  # served by the agent, not the gatekeeper
        r = await c.request("in.move", dx=3, dy=4)  # no response for fire-and-forget; request form still answered by agent routes
        assert r["ok"] or r.get("err") != "host_not_ready"
        locked["v"] = True  # the agent's own probe sees the Winlogon desktop
        for _ in range(60):
            if host.state.snapshot()["state"] == st.LOCKED:
                break
            await asyncio.sleep(0.1)
        assert host.state.snapshot()["state"] == st.LOCKED
        closed = await c.wait_for(lambda m: "_closed" in m, 6)  # phone is dropped from the agent and reconnects to the gatekeeper
        assert closed
        c2 = Client(cfg.loopback_port)
        await c2.connect()
        await c2.send({"t": "auth.login", "username": "test-user", "password": PASSWORD, "device": DEVICE})
        ok = await c2.wait_for(lambda m: m.get("t") == "auth.ok")
        assert ok["host"]["state"]["state"] == st.LOCKED  # gatekeeper reports the true state
        await c.close()
        await c2.close()
        await agent.stop()
        th.stop()

    run(go())
