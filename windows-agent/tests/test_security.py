import time

import pytest

from remotelink_agent.security import channel as ch
from remotelink_agent.security.accounts import AuthError, AuthService
from remotelink_agent.security.identity import Identity
from remotelink_agent.security.passwords import hash_password, validate_new_password, verify_password
from remotelink_agent.security.ratelimit import LoginLimiter, TokenBucket
from remotelink_agent.security.secure_store import SecureStore
from remotelink_agent.security.tokens import TokenService


def make_auth(tmp_path=None):
    store = SecureStore(memory=True)
    return AuthService(store, TokenService(store, 900)), store


def test_password_roundtrip_and_long_password():
    h = hash_password("correct horse battery staple", cost=4)
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)
    long_pw = "a" * 100
    h2 = hash_password(long_pw, cost=4)
    assert not verify_password("a" * 99 + "b", h2)  # no 72-byte truncation
    with pytest.raises(ValueError):
        validate_new_password("short")


def test_secure_store_file_roundtrip(tmp_path):
    p = tmp_path / "s.bin"
    s = SecureStore(p)
    s.set("a", {"marker": "SECRET-PLAINTEXT-MARKER"})
    assert SecureStore(p).get("a") == {"marker": "SECRET-PLAINTEXT-MARKER"}
    assert b"SECRET-PLAINTEXT-MARKER" not in p.read_bytes()  # encrypted at rest


def test_handshake_and_records():
    store = SecureStore(memory=True)
    ident = Identity.load_or_create(store)
    assert Identity.load_or_create(store).fingerprint == ident.fingerprint  # persisted
    c = ch.ClientHandshake()
    reply, srv = ch.server_handshake(ident, c.hello())
    cli, seen_id = c.finish(reply)
    assert seen_id == ident.spki_der
    for i in range(3):
        kind, pt = srv.open(cli.seal(ch.KIND_JSON, b'{"t":"x"}'))
        assert (kind, pt) == (ch.KIND_JSON, b'{"t":"x"}')
        kind, pt = cli.open(srv.seal(ch.KIND_BIN, b"\x00" * 1000))
        assert kind == ch.KIND_BIN and len(pt) == 1000


def test_pinned_identity_mismatch_and_tamper_and_replay():
    ident = Identity.load_or_create(SecureStore(memory=True))
    other = Identity.load_or_create(SecureStore(memory=True))
    c = ch.ClientHandshake(pinned_spki=other.spki_der)
    reply, _ = ch.server_handshake(ident, c.hello())
    with pytest.raises(ch.ChannelError):
        c.finish(reply)
    # tampered signature
    c = ch.ClientHandshake()
    reply, _ = ch.server_handshake(ident, c.hello())
    sig = bytearray(ch.b64d(reply["sig"]))
    sig[-1] ^= 1
    reply["sig"] = ch.b64e(bytes(sig))
    with pytest.raises(ch.ChannelError):
        c.finish(reply)
    # tamper + replay on records
    c = ch.ClientHandshake()
    reply, srv = ch.server_handshake(ident, c.hello())
    cli, _ = c.finish(reply)
    frame = cli.seal(ch.KIND_JSON, b"hello")
    bad = bytearray(frame)
    bad[-1] ^= 1
    with pytest.raises(ch.ChannelError):
        srv.open(bytes(bad))
    srv.open(frame)
    with pytest.raises(ch.ChannelError):
        srv.open(frame)  # replay


def test_login_enrolment_refresh_rotation(monkeypatch):
    monkeypatch.setattr("remotelink_agent.security.accounts.hash_password", lambda p, cost=4: hash_password(p, 4))
    auth, _ = make_auth()
    auth.create_account("test-user", "test-only-password")
    dev = {"id": "device-aaaa-1111", "name": "Phone A"}
    with pytest.raises(AuthError) as e:
        auth.login("test-user", "wrong-test-password", dev, "1.2.3.4")
    assert e.value.code == "bad_credentials"
    r = auth.login("test-user", "test-only-password", dev, "1.2.3.4")
    claims = auth.tokens.verify_access(r.access)
    assert claims["sub"] == dev["id"]
    r2 = auth.refresh(r.refresh, dev["id"], "1.2.3.4")
    assert r2.refresh != r.refresh
    r3 = auth.refresh(r2.refresh, dev["id"], "1.2.3.4")  # normal rotation
    # a second phone is refused unless pairing is opened
    other = {"id": "device-bbbb-2222", "name": "Phone B"}
    with pytest.raises(AuthError) as e:
        auth.login("test-user", "test-only-password", other, "1.2.3.4")
    assert e.value.code == "device_not_approved"
    auth.open_pairing(60)
    auth.login("test-user", "test-only-password", other, "1.2.3.4")
    assert not auth.device_valid(dev["id"])  # replaced: only one phone supported
    with pytest.raises(AuthError):
        auth.refresh(r3.refresh, dev["id"], "1.2.3.4")


def test_refresh_reuse_after_grace_revokes(monkeypatch):
    monkeypatch.setattr("remotelink_agent.security.accounts.hash_password", lambda p, cost=4: hash_password(p, 4))
    auth, store = make_auth()
    auth.create_account("test-user", "test-only-password")
    dev = {"id": "device-aaaa-1111", "name": "P"}
    r = auth.login("test-user", "test-only-password", dev, "ip")
    auth.refresh(r.refresh, dev["id"], "ip")
    st = store.get("auth")
    st["devices"][dev["id"]]["rotated_at"] = time.time() - 1000  # grace window over
    store.set("auth", st)
    with pytest.raises(AuthError):
        auth.refresh(r.refresh, dev["id"], "ip")  # old token replayed
    assert not auth.device_valid(dev["id"])


def test_rate_limits():
    t = [0.0]
    lim = LoginLimiter(threshold=3, clock=lambda: t[0])
    for _ in range(3):
        assert lim.check("ip") == 0
        lim.fail("ip")
    assert lim.check("ip") > 0
    t[0] += 1000
    assert lim.check("ip") == 0
    b = TokenBucket(10, 5, clock=lambda: t[0])
    assert sum(b.allow() for _ in range(20)) == 5
    t[0] += 1
    assert sum(b.allow() for _ in range(20)) == 5


def test_login_rate_limited(monkeypatch):
    monkeypatch.setattr("remotelink_agent.security.accounts.hash_password", lambda p, cost=4: hash_password(p, 4))
    auth, _ = make_auth()
    auth.create_account("test-user", "test-only-password")
    dev = {"id": "device-aaaa-1111", "name": "P"}
    for _ in range(4):
        with pytest.raises(AuthError):
            auth.login("test-user", "wrong-test-password", dev, "9.9.9.9")
    with pytest.raises(AuthError) as e:
        auth.login("test-user", "test-only-password", dev, "9.9.9.9")
    assert e.value.code == "rate_limited" and e.value.retry_after > 0
