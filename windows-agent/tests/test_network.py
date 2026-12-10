"""Endpoint rendezvous, DuckDNS fallbacks (TLS verification stays ON) and tunnel auto-discovery."""
import asyncio
import datetime
import os
import socket
import ssl
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from remotelink_agent.config import ConfigStore
from remotelink_agent.network import rendezvous as rv
from remotelink_agent.network.duckdns import DuckDnsUpdater
from remotelink_agent.network.tunnel import TunnelManager
from remotelink_agent.security.identity import Identity
from remotelink_agent.security.secure_store import SecureStore


def run(coro):
    return asyncio.run(coro)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_identity(tmp_path):
    return Identity.load_or_create(SecureStore(tmp_path / "s.bin", machine=False))


# ------------------------------------------------------------------------------------------------ records
def test_record_sign_verify_roundtrip_and_size(tmp_path):
    ident = make_identity(tmp_path)
    rec = rv.sign_endpoint(ident, "https://Abc-Def-123.trycloudflare.com/", 600, issued=1_800_000_000)
    assert len(rec) < 255  # must fit a DuckDNS TXT record
    ep = rv.verify_endpoint(rec, ident.spki_der, now=1_800_000_100)
    assert (ep.host, ep.issued, ep.ttl) == ("abc-def-123.trycloudflare.com", 1_800_000_000, 600)
    assert ep.url() == "https://abc-def-123.trycloudflare.com"


def test_record_rejects_forgery_expiry_future_rollback_and_garbage(tmp_path):
    ident, other = make_identity(tmp_path), make_identity(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path)
    now = 1_800_000_000
    rec = rv.sign_endpoint(ident, "a-b.trycloudflare.com", 600, issued=now)
    with pytest.raises(rv.RecordError, match="signature"):
        rv.verify_endpoint(rec, other.spki_der, now=now)  # signed by a different key
    # tampered host keeps the old signature -> must fail
    parts = rec.split(".")
    forged = ".".join([parts[0], rv._b64u(f"{now}|600|evil.trycloudflare.com".encode()), parts[2]])
    with pytest.raises(rv.RecordError, match="signature"):
        rv.verify_endpoint(forged, ident.spki_der, now=now)
    with pytest.raises(rv.RecordError, match="expired"):  # old tunnel URLs expire by themselves
        rv.verify_endpoint(rec, ident.spki_der, now=now + 600 + rv.DEFAULT_SKEW + 1)
    rv.verify_endpoint(rec, ident.spki_der, now=now + 600 + rv.DEFAULT_SKEW - 1)  # inside the skew allowance
    with pytest.raises(rv.RecordError, match="future"):
        rv.verify_endpoint(rec, ident.spki_der, now=now - rv.DEFAULT_SKEW - 5)
    with pytest.raises(rv.RecordError, match="older"):  # replay of an older record after a newer one was seen
        rv.verify_endpoint(rec, ident.spki_der, now=now, newest_seen=now + 10)
    for junk in ("", "hello", "rl1.a.b", "rl1.!!!.???", "rl2." + ".".join(parts[1:])):
        with pytest.raises(rv.RecordError):
            rv.verify_endpoint(junk, ident.spki_der, now=now)
    with pytest.raises(rv.RecordError):
        rv.sign_endpoint(ident, "not a host", 600)
    # before the first pairing the phone has no pinned key: syntax-only parse still works
    assert rv.parse_unverified(rec).host == "a-b.trycloudflare.com"


def test_ntfy_topic_is_stable_and_key_derived(tmp_path):
    ident = make_identity(tmp_path)
    assert rv.ntfy_topic(ident.spki_der) == rv.ntfy_topic(ident.spki_der)
    assert rv.ntfy_topic(ident.spki_der).startswith("rl1-") and len(rv.ntfy_topic(ident.spki_der)) == 36


# ------------------------------------------------------------------------------------------------ DuckDNS
def make_ca_and_cert(name: str, ca=None):
    """Returns (ca_cert_pem, server_cert_pem, server_key_pem) - a throwaway CA and a leaf for `name`."""
    ca_key = ec.generate_private_key(ec.SECP256R1()) if ca is None else ca[0]
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")])
    ca_cert = ca[1] if ca else (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
                                .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
                                .not_valid_after(now + datetime.timedelta(days=2))
                                .add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])).issuer_name(ca_cert.subject)
            .public_key(key.public_key()).serial_number(2).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False).sign(ca_key, hashes.SHA256()))
    pem = lambda o, **k: o.public_bytes(serialization.Encoding.PEM) if hasattr(o, "public_bytes") else None
    return (ca_cert.public_bytes(serialization.Encoding.PEM), cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
            (ca_key, ca_cert))


def server_ctx(cert_pem, key_pem, tmp_path):
    c, k = tmp_path / "c.pem", tmp_path / "k.pem"
    c.write_bytes(cert_pem), k.write_bytes(key_pem)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(c), str(k))
    return ctx


class FakeAgent:
    def __init__(self, tmp_path, **cfg):
        self.cfg = ConfigStore(tmp_path / "config.json")
        if cfg:
            self.cfg.update(**cfg)
        self.store = SecureStore(tmp_path / "secrets.bin", machine=False)
        self.identity = Identity.load_or_create(self.store)
        self.published = []


async def duck_env(tmp_path, leaf_name="duck.test", http_hits=None):
    """TLS 'DuckDNS' on 127.0.0.1 + a DoH endpoint that answers 127.0.0.1 for duck.test."""
    ca_pem, cert_pem, key_pem, _ = make_ca_and_cert(leaf_name)
    seen = []

    async def update(request):
        seen.append(dict(request.query))
        return web.Response(text="OK\n127.0.0.1\n\nUPDATED")

    async def doh(request):
        return web.json_response({"Status": 0, "Answer": [{"name": request.query["name"], "type": 1, "TTL": 60, "data": "127.0.0.1"}]})

    app = web.Application()
    app.router.add_get("/update", update)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port, ssl_context=server_ctx(cert_pem, key_pem, tmp_path)).start()
    dapp = web.Application()
    dapp.router.add_get("/resolve", doh)
    drunner = web.AppRunner(dapp)
    await drunner.setup()
    dport = free_port()
    await web.TCPSite(drunner, "127.0.0.1", dport).start()
    client_ctx = ssl.create_default_context(cadata=ca_pem.decode())
    return SimpleNamespace(port=port, dport=dport, seen=seen, ctx=client_ctx, runners=[runner, drunner])


def test_duckdns_falls_back_to_doh_resolution_with_tls_verified(tmp_path):
    async def go():
        env = await duck_env(tmp_path)
        agent = FakeAgent(tmp_path, duckdns_subdomain="test-user")
        agent.store.set("duckdns_token", "tok")
        up = DuckDnsUpdater(agent)
        up.base_host, up.base_port, up.ssl_context = "duck.test", env.port, env.ctx
        up.doh_endpoints, up.doh_ssl_context = [f"http://127.0.0.1:{env.dport}/resolve"], env.ctx
        up.set_txt("rl1.AAAA.BBBB")
        ok = await up.update()  # system DNS cannot resolve duck.test -> HTTPS fails -> DoH-resolved HTTPS succeeds
        assert ok and up.status["via"] == "https via DoH", up.status
        assert env.seen[-1]["domains"] == "test-user" and env.seen[-1]["txt"] == "rl1.AAAA.BBBB"
        up.set_txt("")  # tunnel went down: the TXT record is cleared explicitly
        assert await up.update()
        assert env.seen[-1].get("clear") == "true"
        for r in env.runners:
            await r.cleanup()
    run(go())


def test_duckdns_never_disables_tls_verification_or_downgrades_silently(tmp_path):
    async def go():
        env = await duck_env(tmp_path)
        wrong_ctx = ssl.create_default_context(cadata=make_ca_and_cert("other.test")[0].decode())  # does not trust our CA
        agent = FakeAgent(tmp_path, duckdns_subdomain="test-user")
        agent.store.set("duckdns_token", "tok")
        up = DuckDnsUpdater(agent)
        up.base_host, up.base_port, up.ssl_context = "duck.test", env.port, wrong_ctx
        up.doh_endpoints, up.doh_ssl_context = [f"http://127.0.0.1:{env.dport}/resolve"], wrong_ctx
        ok = await up.update()
        assert not ok and up.status["state"] == "error"
        assert "http:" not in up.status["detail"].replace("https", "")  # plain HTTP was NOT attempted (opt-in only)
        assert env.seen == []  # the update request never reached the server through an unverified connection
        for r in env.runners:
            await r.cleanup()
    run(go())


# ------------------------------------------------------------------------------------------------ tunnel
def test_tunnel_auto_starts_detects_url_and_republishes_after_restart(tmp_path, monkeypatch):
    async def go():
        agent = FakeAgent(tmp_path, cloudflared_path="test-cloudflared", tunnel_mode="auto", loopback_port=18444)
        pubs = []
        agent.publisher = SimpleNamespace(set_host=lambda h: pubs.append(h))
        processes = []

        class FakeStdout:
            def __init__(self, process, n):
                self.process, self.n = process, n

            def __aiter__(self):
                return self.lines()

            async def lines(self):
                yield f"INF | https://example-test-{self.n}.trycloudflare.com |".encode()
                await self.process.finished.wait()

        class FakeProcess:
            def __init__(self, n):
                self.returncode = None
                self.finished = asyncio.Event()
                self.stdout = FakeStdout(self, n)

            async def wait(self):
                await self.finished.wait()
                return self.returncode

            def terminate(self):
                self.returncode = 0
                self.finished.set()

        async def fake_spawn(*_args, **_kwargs):
            proc = FakeProcess(len(processes) + 1)
            processes.append(proc)
            return proc

        monkeypatch.setattr(TunnelManager, "exe", lambda _self: "test-cloudflared")
        monkeypatch.setattr(TunnelManager, "kill_stale", lambda *_args: 0)
        monkeypatch.setattr("asyncio.create_subprocess_exec", fake_spawn)
        tm = TunnelManager(agent)
        task = asyncio.create_task(tm.run())
        for _ in range(100):
            if tm.status["state"] == "up":
                break
            await asyncio.sleep(0.05)
        assert tm.status["url"] == "https://example-test-1.trycloudflare.com" and pubs[-1] == "example-test-1.trycloudflare.com"
        tm._terminate()  # tunnel dies (laptop reboot / cloudflared crash): a *new* URL must be discovered and published
        for _ in range(300):
            if tm.status["url"].endswith("example-test-2.trycloudflare.com"):
                break
            await asyncio.sleep(0.05)
        assert tm.status["url"] == "https://example-test-2.trycloudflare.com"
        assert pubs[-1] == "example-test-2.trycloudflare.com" and "" in pubs  # old host was withdrawn in between
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert pubs[-1] == ""  # nothing stale is left published after shutdown
    run(go())


def test_tunnel_auto_without_cloudflared_is_quiet_not_an_error(tmp_path, monkeypatch):
    async def go():
        monkeypatch.setattr("shutil.which", lambda _n: None)
        agent = FakeAgent(tmp_path, tunnel_mode="auto", cloudflared_path="")
        monkeypatch.setattr(TunnelManager, "exe", lambda self: None)
        tm = TunnelManager(agent)
        task = asyncio.create_task(tm.run())
        await asyncio.sleep(0.2)
        assert tm.status["state"] == "unavailable"
        task.cancel()
    run(go())


def test_publisher_resigns_and_clears(tmp_path):
    async def go():
        agent = FakeAgent(tmp_path, endpoint_ttl_seconds=600, rendezvous_ntfy=False)
        txts = []
        agent.duckdns = SimpleNamespace(set_txt=lambda v: txts.append(v))
        pub = rv.EndpointPublisher(agent)
        pub.set_host("x-y.trycloudflare.com")
        await pub.publish_once()
        ep = rv.verify_endpoint(txts[-1], agent.identity.spki_der)
        assert ep.host == "x-y.trycloudflare.com" and ep.ttl == 600
        pub.set_host("")
        await pub.publish_once()
        assert txts[-1] == ""
    run(go())
