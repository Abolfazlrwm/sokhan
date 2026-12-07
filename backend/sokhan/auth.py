"""Password hashing and API token helpers.

Deliberately standard-library only: scrypt for passwords, SHA-256 for token
verification (the raw token is never stored server-side).
"""

import hashlib
import hmac
import secrets

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt.encode("ascii"), n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    ).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    candidate = hashlib.scrypt(
        password.encode("utf-8"), salt=salt.encode("ascii"), n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    ).hex()
    return secrets_equal(candidate, digest)


def secrets_equal(provided: str, expected: str) -> bool:
    """Constant-time comparison that never raises on hostile input.

    ``secrets.compare_digest`` rejects ``str`` arguments holding non-ASCII
    characters with a TypeError. Header and cookie values are decoded as
    Latin-1, so a single byte above 0x7F in a CSRF header, admin key, bot
    secret or device cookie used to surface as a 500. Comparing the UTF-8
    bytes keeps the timing guarantee and turns such input into a mismatch.
    """
    return hmac.compare_digest(
        provided.encode("utf-8", "surrogatepass"),
        expected.encode("utf-8", "surrogatepass"),
    )


def generate_token() -> str:
    return secrets.token_hex(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token_for(token: str) -> str:
    """The CSRF token bound to a session token (stateless double submit).

    It is an HMAC keyed by the session token itself, so the server can
    recompute it from the cookie without storing anything, and a cross-site
    page that cannot read the cookie cannot derive it either.
    """
    return hmac.new(token.encode("utf-8"), b"sokhan-csrf-v1", hashlib.sha256).hexdigest()
