"""Time-based one-time passwords (RFC 6238, SHA-1, 6 digits, 30 seconds: what authenticator apps support)."""

import base64
import hashlib
import hmac
import secrets
import time
from urllib.parse import quote

import segno

STEP = 30


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int, digits: int = 6) -> str:
    mac = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    at = mac[-1] & 15
    return str((int.from_bytes(mac[at:at + 4], "big") & 0x7FFFFFFF) % 10**digits).zfill(digits)


def matching_step(secret: str, code: str, after: int, now: float | None = None) -> int | None:
    """The time step a code belongs to, allowing one step of clock drift. Steps up to ``after`` were used already."""
    current = int((time.time() if now is None else now) // STEP)
    for step in (current, current - 1, current + 1):
        if step > after and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def uri(secret: str, account: str, issuer: str = "Wanger Build") -> str:
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}"


def qr(text: str) -> dict[str, int | str]:
    """The QR code as one SVG path, so the page needs no image request and no script library."""
    rows = [bytes(r) for r in segno.make(text, error="m").matrix]
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, dark in enumerate(row) if dark)
    return {"size": len(rows), "path": path}


def new_recovery_codes(count: int = 10) -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return ["-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(2)) for _ in range(count)]
