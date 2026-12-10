"""Long-term agent identity: one ECDSA P-256 key. The same key backs the self-signed TLS certificate and
the signature in the end-to-end handshake, so a single fingerprint (SHA-256 of the public key) is what
the phone pins on first pairing."""
from __future__ import annotations

import datetime
import hashlib
import ssl
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .secure_store import SecureStore


class Identity:
    def __init__(self, key: ec.EllipticCurvePrivateKey, cert_pem: bytes) -> None:
        self._key = key
        self.cert_pem = cert_pem
        self.key_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        self.spki_der = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    @classmethod
    def load_or_create(cls, store: SecureStore) -> "Identity":
        data = store.get("identity")
        if data:
            key = serialization.load_pem_private_key(data["key"].encode("ascii"), None)
            return cls(key, data["cert"].encode("ascii"))
        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.datetime.now(datetime.timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "RemoteLink Agent")])
        cert = (
            x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.DNSName("remotelink")]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .sign(key, hashes.SHA256())
        )
        ident = cls(key, cert.public_bytes(serialization.Encoding.PEM))
        store.set("identity", {"key": ident.key_pem.decode("ascii"), "cert": ident.cert_pem.decode("ascii")})
        return ident

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.spki_der).hexdigest()

    @property
    def fingerprint_short(self) -> str:
        f = self.fingerprint[:16].upper()
        return " ".join(f[i:i + 4] for i in range(0, 16, 4))

    def sign(self, data: bytes) -> bytes:
        return self._key.sign(data, ec.ECDSA(hashes.SHA256()))

    def ssl_context(self) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        with tempfile.TemporaryDirectory() as d:
            c, k = Path(d) / "c.pem", Path(d) / "k.pem"
            c.write_bytes(self.cert_pem)
            k.write_bytes(self.key_pem)
            ctx.load_cert_chain(str(c), str(k))
        return ctx
