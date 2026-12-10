"""Password hashing: bcrypt (cost 12) over a SHA-256 pre-hash (avoids bcrypt's 72-byte truncation)."""
from __future__ import annotations

import base64
import hashlib

import bcrypt

COST = 12
_COMMON = {"password", "12345678", "123456789", "qwertyuiop", "11111111", "iloveyou", "password1", "abcd1234"}


def _prep(password: str) -> bytes:
    return base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())


def hash_password(password: str, cost: int = COST) -> str:
    return bcrypt.hashpw(_prep(password), bcrypt.gensalt(cost)).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_prep(password), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def validate_new_password(password: str, username: str = "") -> None:
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("Password must be at least 8 characters (12+ recommended)")
    if len(password) > 128:
        raise ValueError("Password is too long (max 128)")
    if password.lower() in _COMMON or (username and password.lower() == username.lower()):
        raise ValueError("Password is too easy to guess")
