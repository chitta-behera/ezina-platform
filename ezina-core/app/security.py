"""Passwords (argon2id), random tokens (only their SHA-256 is stored) and signed short-lived values."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_ph = PasswordHasher()  # argon2id with the library's current defaults
PASSWORD_MIN, PASSWORD_MAX = 10, 128
# a valid argon2 hash of a random password: verified against when the email is unknown, so timing reveals nothing
_DUMMY_HASH = _ph.hash(secrets.token_urlsafe(16))


def password_problem(password: str, *, email: str = "", names: tuple[str, ...] = ()) -> str | None:
    """None when acceptable, else the message for the user."""
    if len(password) < PASSWORD_MIN:
        return f"Use at least {PASSWORD_MIN} characters."
    if len(password) > PASSWORD_MAX:
        return f"Use at most {PASSWORD_MAX} characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Use both letters and numbers."
    low = password.lower()
    local = email.split("@")[0].lower()
    if (local and len(local) >= 4 and local in low) or any(n and len(n) >= 4 and n.lower() in low for n in names):
        return "Don't use your name or email address in the password."
    return None


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _ph.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _ph.check_needs_rehash(password_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(key: str, data: dict, ttl_seconds: int) -> str:
    """A tamper-proof, expiring value (HMAC-SHA256) for cookies such as the Google sign-in state."""
    body = _b64(json.dumps({**data, "exp": int(time.time()) + ttl_seconds}, separators=(",", ":")).encode())
    mac = _b64(hmac.new(key.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{mac}"


def unsign(key: str, value: str | None) -> dict | None:
    if not value or "." not in value:
        return None
    body, mac = value.rsplit(".", 1)
    good = _b64(hmac.new(key.encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(mac, good):
        return None
    try:
        data = json.loads(_unb64(body))
    except ValueError:
        return None
    return data if data.get("exp", 0) >= time.time() else None
