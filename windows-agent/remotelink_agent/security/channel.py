"""End-to-end secure channel used *inside* the WebSocket (defence in depth on top of TLS).

Why: with the Cloudflare-tunnel fallback, TLS ends at Cloudflare's edge; this layer keeps passwords, keystrokes and
screen frames unreadable to the tunnel, and lets the phone verify it talks to *your* laptop (pinned identity key)
even if DNS or the tunnel URL is spoofed.

Handshake (signed ephemeral ECDH, P-256), JSON text frames:
  C->S {"t":"hello","v":1,"cpub":b64(SPKI),"cn":b64(16)}
  S->C {"t":"hello.ok","v":1,"spub":b64(SPKI),"sn":b64(16),"id":b64(SPKI identity),"sig":b64(DER ECDSA)}
  th   = SHA256("RL1-handshake" || lp(cpub) || lp(cn) || lp(spub) || lp(sn) || lp(id))      lp(x)=u16be(len)||x
  sig  = ECDSA-SHA256(identity_key, "RL1-server-sig" || th)
  prk  = HMAC(salt = cn||sn, ikm = ECDH(shared))
  info = "RL1-keys" || th ; T1 = HMAC(prk, info||01) -> client->server key ; T2 = HMAC(prk, T1||info||02) -> server->client key
Records (binary WS frames): kind(1) || counter(8, BE) || AES-256-GCM(ciphertext||tag); nonce = 0000 || counter; AAD = kind||counter.
Counters must strictly increase (replay/reorder protection). kind 1 = JSON message, kind 2 = binary payload.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KIND_JSON = 1
KIND_BIN = 2


class ChannelError(Exception):
    pass


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def b64d(s: str) -> bytes:
    try:
        return base64.b64decode(s.encode("ascii"), validate=True)
    except Exception as e:
        raise ChannelError("bad base64") from e


def spki(pub) -> bytes:
    return pub.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _lp(b: bytes) -> bytes:
    return struct.pack(">H", len(b)) + b


def transcript_hash(cpub: bytes, cn: bytes, spub: bytes, sn: bytes, ident: bytes) -> bytes:
    return hashlib.sha256(b"RL1-handshake" + _lp(cpub) + _lp(cn) + _lp(spub) + _lp(sn) + _lp(ident)).digest()


def derive_keys(shared: bytes, cn: bytes, sn: bytes, th: bytes) -> tuple[bytes, bytes]:
    prk = hmac.new(cn + sn, shared, hashlib.sha256).digest()
    info = b"RL1-keys" + th
    t1 = hmac.new(prk, info + b"\x01", hashlib.sha256).digest()
    t2 = hmac.new(prk, t1 + info + b"\x02", hashlib.sha256).digest()
    return t1, t2


def _load_p256_public(der: bytes) -> ec.EllipticCurvePublicKey:
    try:
        key = serialization.load_der_public_key(der)
    except Exception as e:
        raise ChannelError("bad public key") from e
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ChannelError("public key must be P-256")
    return key


class Channel:
    """AEAD record layer. One instance per connection; not thread-safe (use one sender at a time)."""

    def __init__(self, send_key: bytes, recv_key: bytes) -> None:
        self._s = AESGCM(send_key)
        self._r = AESGCM(recv_key)
        self._send_ctr = 0
        self._recv_ctr = -1

    @staticmethod
    def _nonce(ctr: int) -> bytes:
        return b"\x00\x00\x00\x00" + struct.pack(">Q", ctr)

    def seal(self, kind: int, plaintext: bytes) -> bytes:
        ctr = self._send_ctr
        self._send_ctr += 1
        hdr = bytes([kind]) + struct.pack(">Q", ctr)
        return hdr + self._s.encrypt(self._nonce(ctr), plaintext, hdr)

    def open(self, data: bytes) -> tuple[int, bytes]:
        if len(data) < 9 + 16:
            raise ChannelError("short frame")
        hdr = bytes(data[:9])
        kind = hdr[0]
        ctr = struct.unpack(">Q", hdr[1:])[0]
        if ctr <= self._recv_ctr:
            raise ChannelError("replayed or reordered frame")
        try:
            pt = self._r.decrypt(self._nonce(ctr), bytes(data[9:]), hdr)
        except InvalidTag as e:
            raise ChannelError("authentication failed") from e
        self._recv_ctr = ctr
        return kind, pt


def server_handshake(identity, hello: dict) -> tuple[dict, Channel]:
    """identity needs .spki_der and .sign(bytes)."""
    if hello.get("t") != "hello" or hello.get("v") != 1:
        raise ChannelError("unsupported hello")
    cpub, cn = b64d(hello.get("cpub", "")), b64d(hello.get("cn", ""))
    if len(cn) != 16 or not 60 <= len(cpub) <= 200:
        raise ChannelError("bad hello fields")
    peer = _load_p256_public(cpub)
    eph = ec.generate_private_key(ec.SECP256R1())
    spub, sn = spki(eph.public_key()), os.urandom(16)
    ident = identity.spki_der
    th = transcript_hash(cpub, cn, spub, sn, ident)
    sig = identity.sign(b"RL1-server-sig" + th)
    c2s, s2c = derive_keys(eph.exchange(ec.ECDH(), peer), cn, sn, th)
    reply = {"t": "hello.ok", "v": 1, "spub": b64e(spub), "sn": b64e(sn), "id": b64e(ident), "sig": b64e(sig)}
    return reply, Channel(send_key=s2c, recv_key=c2s)


class ClientHandshake:
    """Reference client (used by tests/tools; the Android app implements the same steps in Kotlin)."""

    def __init__(self, pinned_spki: bytes | None = None) -> None:
        self.pinned = pinned_spki
        self._eph = ec.generate_private_key(ec.SECP256R1())
        self._cpub = spki(self._eph.public_key())
        self._cn = os.urandom(16)

    def hello(self) -> dict:
        return {"t": "hello", "v": 1, "cpub": b64e(self._cpub), "cn": b64e(self._cn)}

    def finish(self, reply: dict) -> tuple[Channel, bytes]:
        if reply.get("t") != "hello.ok":
            raise ChannelError("unexpected handshake reply")
        spub, sn = b64d(reply["spub"]), b64d(reply["sn"])
        ident, sig = b64d(reply["id"]), b64d(reply["sig"])
        if self.pinned is not None and not hmac.compare_digest(self.pinned, ident):
            raise ChannelError("server identity does not match the pinned key")
        th = transcript_hash(self._cpub, self._cn, spub, sn, ident)
        try:
            _load_p256_public(ident).verify(sig, b"RL1-server-sig" + th, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature as e:
            raise ChannelError("bad server signature") from e
        shared = self._eph.exchange(ec.ECDH(), _load_p256_public(spub))
        c2s, s2c = derive_keys(shared, self._cn, sn, th)
        return Channel(send_key=c2s, recv_key=s2c), ident
