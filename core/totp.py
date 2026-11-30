"""Time-based one-time passwords (RFC 6238) using only the standard library.

Works with Google Authenticator, Microsoft Authenticator, Authy, 1Password, Bitwarden, etc.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30
DIGITS = 6


def new_secret() -> str:
    """160-bit random secret, base32 (what authenticator apps expect)."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret_b32: str) -> bytes:
    cleaned = secret_b32.replace(" ", "").upper()
    return base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))


def code_at(secret_b32: str, counter: int, digits: int = DIGITS) -> str:
    digest = hmac.new(_key(secret_b32), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def current_code(secret_b32: str, now: float | None = None) -> str:
    return code_at(secret_b32, int((now if now is not None else time.time()) // STEP))


def verify(secret_b32: str, code: str, now: float | None = None, window: int = 1) -> int | None:
    """Return the matching time-step counter, or None. Accepts +/- `window` steps of clock drift."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    counter = int((now if now is not None else time.time()) // STEP)
    matched = None
    for c in range(counter - window, counter + window + 1):  # no early exit: constant work
        if hmac.compare_digest(code_at(secret_b32, c), code):
            matched = c
    return matched


def provisioning_uri(secret_b32: str, username: str, issuer: str = "Home Records") -> str:
    label = quote(f"{issuer}:{username}")
    return (f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP}")


def pretty_secret(secret_b32: str) -> str:
    return " ".join(secret_b32[i:i + 4] for i in range(0, len(secret_b32), 4))
