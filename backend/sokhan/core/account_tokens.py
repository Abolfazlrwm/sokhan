"""Signed, expiring links for password reset and email verification.

Stateless by design - nothing is stored, so there is no token table to
clean up and nothing to leak from a database dump. A token is

    base64url(JSON {"p": purpose, "u": user id, "x": expiry}) "." base64url(HMAC)

where the HMAC-SHA256 covers the payload *and* a server-side binding that
is never part of the token:

- password reset: a digest of the account's current password hash, so the
  link is single-use - it dies the moment the password changes (including
  through the link itself) - and every older reset link dies with it;
- email verification: the account's current email address.

The HMAC key is derived from the server secret that signs the login device
cookies (``DEVICE_COOKIE_SECRET`` or the key generated in DATA_DIR), under
its own label, so the two kinds of signature can never be swapped.
Rotating that secret invalidates every outstanding link.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from dataclasses import dataclass

PASSWORD_RESET = "password-reset"
VERIFY_EMAIL = "verify-email"
_PURPOSES = frozenset({PASSWORD_RESET, VERIFY_EMAIL})

# Real tokens are ~150 characters; anything far longer is refused before
# any decoding work.
MAX_TOKEN_LENGTH = 512
_TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")
_KEY_LABEL = b"sokhan-account-link-v1"


@dataclass(frozen=True)
class LinkClaims:
    purpose: str
    user_id: str
    expires_at: int


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def derive_key(server_secret: bytes) -> bytes:
    return hmac.new(server_secret, _KEY_LABEL, hashlib.sha256).digest()


def password_binding(password_hash: str) -> str:
    """What a reset link is bound to: changes whenever the password does."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()


def _signature(key: bytes, payload: str, binding: str) -> str:
    message = f"{payload}.{binding}".encode()
    return _b64encode(hmac.new(key, message, hashlib.sha256).digest())


def issue(key: bytes, purpose: str, user_id: str, binding: str, expires_at: int) -> str:
    if purpose not in _PURPOSES:
        raise ValueError(f"unknown link purpose {purpose!r}")
    claims = {"p": purpose, "u": user_id, "x": int(expires_at)}
    payload = _b64encode(json.dumps(claims, separators=(",", ":")).encode())
    return f"{payload}.{_signature(key, payload, binding)}"


def read_claims(token: str, purpose: str, now: float) -> LinkClaims | None:
    """The claims of a well-formed, unexpired token for ``purpose``.

    Not yet proof of anything: the signature can only be checked once the
    caller has loaded the account the claims name (see :func:`verify`).
    """
    if not token or len(token) > MAX_TOKEN_LENGTH or not _TOKEN_SHAPE.match(token):
        return None
    payload = token.partition(".")[0]
    try:
        claims = json.loads(_b64decode(payload))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(claims, dict):
        return None
    user_id, expires_at = claims.get("u"), claims.get("x")
    if claims.get("p") != purpose or not isinstance(user_id, str) or not user_id:
        return None
    if not isinstance(expires_at, int) or isinstance(expires_at, bool) or expires_at <= now:
        return None
    return LinkClaims(purpose=purpose, user_id=user_id, expires_at=expires_at)


def verify(key: bytes, token: str, binding: str) -> bool:
    """Whether ``token`` was signed by this server for this ``binding``."""
    payload, _, signature = token.partition(".")
    return hmac.compare_digest(signature, _signature(key, payload, binding))
