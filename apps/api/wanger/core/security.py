import base64
import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings
from .errors import Invalid

_hasher = PasswordHasher()
# Verified against when an account does not exist, so response time does not reveal which e-mails are registered.
_DUMMY = _hasher.hash(secrets.token_hex(16))
_COMMON = {"password", "12345678", "123456789", "qwertyuiop", "wangerbuild", "construction", "password123"}


def check_password_strength(password: str, *context: str) -> None:
    if len(password) < 10 or len(password) > 200:
        raise Invalid("Use a password of 10 to 200 characters", details={"field": "password"})
    lowered = password.lower()
    if lowered in _COMMON or len(set(password)) < 5 or any(c and c.lower() in (lowered, lowered[:len(c)])
                                                           for c in context if len(c) > 5):
        raise Invalid("That password is too easy to guess", details={"field": "password"})


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored: str | None) -> bool:
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def new_token(prefix: str = "") -> tuple[str, str]:
    """Return ``(token, digest)``. Only the digest is stored."""
    token = prefix + secrets.token_urlsafe(32)
    return token, digest(token)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _fernet() -> Fernet:
    key = hashlib.sha256(b"wanger-secrets:" + get_settings().secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        raise Invalid("A stored secret cannot be read. WANGER_SECRET_KEY may have changed.") from None


def sign(secret: str, body: bytes, timestamp: str) -> str:
    return hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
