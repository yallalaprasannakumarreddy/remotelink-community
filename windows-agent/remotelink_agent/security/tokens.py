"""Session tokens: short-lived HS256 JWT access tokens + rotating opaque refresh tokens (stored hashed)."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time

import jwt

from .secure_store import SecureStore

ISSUER = "remotelink-agent"


class TokenService:
    def __init__(self, store: SecureStore, ttl_seconds: int = 900) -> None:
        self.ttl = ttl_seconds
        secret = store.get("jwt_secret")
        if not secret:
            secret = base64.b64encode(os.urandom(32)).decode("ascii")
            store.set("jwt_secret", secret)
        self._secret = base64.b64decode(secret)

    def issue_access(self, device_id: str, session_id: str) -> tuple[str, float]:
        now = time.time()
        exp = now + self.ttl
        token = jwt.encode(
            {"iss": ISSUER, "sub": device_id, "sid": session_id, "iat": int(now), "exp": int(exp)},
            self._secret, algorithm="HS256",
        )
        return token, exp

    def verify_access(self, token: str) -> dict:
        return jwt.decode(token, self._secret, algorithms=["HS256"], issuer=ISSUER,
                          options={"require": ["exp", "iat", "sub", "sid"]})

    @staticmethod
    def new_refresh() -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        return token, TokenService.hash_refresh(token)

    @staticmethod
    def hash_refresh(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
