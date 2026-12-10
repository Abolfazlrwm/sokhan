"""Registration and login endpoints.

Deliberately lightweight for v1:

- email + password (scrypt-hashed) for the web dashboard; the API token is
  shown once and stored server-side only as a SHA-256 hash
- POST /auth/telegram lets the bot create or resume an account per Telegram id
- POST /auth/token-login lets a user paste the connect code shown by the bot
  to link their browser session
- POST /auth/logout revokes the caller's token
- GET /auth/session tells a signed-in client who it is (401 otherwise);
  GET /auth/status answers visitors too, with `signed_in: false`
- POST /auth/password changes the password of a signed-in web account
- password reset and address verification by email live in routes_email;
  sign-up and password changes here queue the matching emails

Sign-in through the web flows (register, login, token-login) also sets the
token as an httpOnly session cookie, so the dashboard never has to keep it
in script-readable storage. The JSON body still carries `api_token` for API
clients and the bot.

Login throttling uses OWASP "device cookies" (audit SEC-08). Keying failures
on the client IP does not work behind the web proxy — every browser request
reaches the API from the web container's address, so anyone could lock a
user out with a handful of wrong passwords. Instead, a successful sign-in
leaves a signed ``sokhan_device`` cookie: a fresh random nonce plus an
HMAC over the user id and nonce, keyed by a server-side secret
(``DEVICE_COOKIE_SECRET``, or a random key persisted in DATA_DIR on first
use; rotating it revokes every device cookie). Attempts that
carry a valid device cookie are throttled per device; all other attempts
share one bucket per email. An attacker can exhaust only the untrusted
bucket — browsers the user signed in with before keep working.

Unknown emails still pay for one scrypt evaluation, so response timing does
not reveal which addresses have accounts (audit SEC-10).
"""

import hashlib
import hmac
import re
import secrets
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sokhan.api import account_mail
from sokhan.api.deps import (
    SESSION_COOKIE,
    find_user,
    get_current_user,
    get_optional_token,
    get_request_token,
    require_bot,
)
from sokhan.api.responses import errors
from sokhan.auth import (
    csrf_token_for,
    generate_token,
    hash_password,
    secrets_equal,
    token_hash,
    verify_password,
)
from sokhan.config import get_settings
from sokhan.core.mail import mail_enabled
from sokhan.core.throttle import FailureThrottle
from sokhan.db import get_db
from sokhan.models import User, utcnow
from sokhan.schemas import AuthResponse, SessionOut, SessionStatus, WellFormedText

router = APIRouter(prefix="/auth", tags=["auth"])

_EMAIL_PATTERN = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
# Synthetic addresses of bot accounts (``tg-<id>@...``). Nobody may sign up
# with one: squatting ``tg-<id>@`` would make that Telegram user's first
# bot login collide on the unique email and fail forever.
TELEGRAM_EMAIL_DOMAIN = "telegram.sokhan.local"
# RFC 5321 caps a forward-path at 320 octets; 254 for the address itself.
_MAX_EMAIL_LENGTH = 254
_MIN_PASSWORD_LENGTH = 8


DEVICE_COOKIE = "sokhan_device"
_DEVICE_COOKIE_MAX_AGE = 365 * 24 * 3600
# Burned on unknown emails so they cost the same scrypt time as real ones.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_hex(16))


_NONCE = re.compile(r"^[0-9a-f]{32}$")
_TOKEN_FORMAT = re.compile(r"[0-9a-f]{64}")
_device_key_cache: bytes | None = None


def _device_key() -> bytes:
    """Server-side HMAC key for device cookies (never derived from user data)."""
    global _device_key_cache
    configured = get_settings().device_cookie_secret
    if configured:
        return configured.encode("utf-8")
    if _device_key_cache is None:
        from pathlib import Path

        path = Path(get_settings().data_dir) / ".device_cookie_key"
        try:
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(secrets.token_bytes(32))
                path.chmod(0o600)
            _device_key_cache = path.read_bytes()
        except OSError:
            # Read-only storage: a per-process key still protects the
            # cookies; they just do not survive a restart.
            _device_key_cache = secrets.token_bytes(32)
    return _device_key_cache


def _device_proof(user_id: str, nonce: str) -> str:
    message = f"sokhan-device-v1:{user_id}:{nonce}".encode()
    return hmac.new(_device_key(), message, hashlib.sha256).hexdigest()


def _trusted_device(request: Request, user: User | None) -> str | None:
    """The device nonce if the request carries a valid cookie for ``user``."""
    if user is None:
        return None
    nonce, _, proof = request.cookies.get(DEVICE_COOKIE, "").partition(".")
    if not _NONCE.match(nonce) or not proof:
        return None
    if not secrets_equal(proof, _device_proof(user.id, nonce)):
        return None
    return nonce


def _remember_device(request: Request, response: Response, user: User) -> None:
    # Always a fresh server-generated nonce: nothing from the request is
    # ever echoed back into the cookie.
    nonce = secrets.token_hex(16)
    response.set_cookie(
        DEVICE_COOKIE,
        f"{nonce}.{_device_proof(user.id, nonce)}",
        max_age=_DEVICE_COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        secure=_cookie_is_secure(request),
        samesite=get_settings().auth_cookie_samesite,
    )


class Credentials(BaseModel):
    email: WellFormedText
    password: WellFormedText


class Registration(Credentials):
    # Language of the verification email (the dashboard sends its own).
    locale: Literal["fa", "en"] = "fa"


class TelegramLogin(BaseModel):
    telegram_id: int
    username: WellFormedText | None = None


class TokenLogin(BaseModel):
    api_token: WellFormedText


class PasswordChange(BaseModel):
    current_password: WellFormedText
    new_password: WellFormedText
    # Language of the "your password changed" notice.
    locale: Literal["fa", "en"] = "fa"


def _validate_credentials(email: str, password: str) -> str:
    email = email.strip().lower()
    # Length check first: it bounds any regex work to a constant maximum,
    # so even a pathological input cannot burn cycles in the matcher.
    if not email or len(email) > _MAX_EMAIL_LENGTH:
        raise HTTPException(422, "invalid email address")
    if not _EMAIL_PATTERN.match(email):
        raise HTTPException(422, "invalid email address")
    if email.endswith(f"@{TELEGRAM_EMAIL_DOMAIN}"):
        raise HTTPException(422, "this email domain is reserved for bot accounts")
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise HTTPException(
            422,
            f"password too short (minimum {_MIN_PASSWORD_LENGTH} characters)",
        )
    return email


def _cookie_is_secure(request: Request) -> bool:
    """Whether the session cookie gets the Secure attribute.

    `auto` (the default) follows the scheme the browser used: HTTPS directly
    or behind a proxy that sets X-Forwarded-Proto. Browsers drop a Secure
    cookie that arrives over plain http (Safari even on localhost), which
    left plain-http installs unable to stay signed in.
    """
    mode = get_settings().auth_cookie_secure.strip().lower()
    if mode in ("true", "1", "yes"):
        return True
    if mode in ("false", "0", "no"):
        return False
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def _start_session(request: Request, response: Response, user: User, token: str) -> AuthResponse:
    """Set the httpOnly session cookie and answer with the CSRF token."""
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.auth_cookie_max_age_days * 24 * 3600,
        path="/",
        httponly=True,
        secure=_cookie_is_secure(request),
        samesite=settings.auth_cookie_samesite,
    )
    return AuthResponse(
        id=user.id, email=user.email, api_token=token, csrf_token=csrf_token_for(token)
    )


def _end_session(request: Request, response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=_cookie_is_secure(request),
        samesite=settings.auth_cookie_samesite,
    )


@router.post("/register", response_model=AuthResponse, responses=errors(409))
def register(
    payload: Registration,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    session: Session = Depends(get_db),
) -> AuthResponse:
    """Create an email account and sign it in.

    When the server sends email, a verification link goes to the address
    in the background; the account works right away unless
    REQUIRE_VERIFIED_EMAIL holds uploads until the link is opened.
    """
    email = _validate_credentials(payload.email, payload.password)
    if session.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    token = generate_token()
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        token_hash=token_hash(token),
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        # A concurrent sign-up for the same address won the race between
        # the check above and this INSERT; the unique index decided.
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered") from None
    account_mail.queue_verification(background, user, payload.locale, _device_key())
    _remember_device(request, response, user)
    return _start_session(request, response, user, token)


_login_throttle: FailureThrottle | None = None


def get_login_throttle() -> FailureThrottle:
    global _login_throttle
    if _login_throttle is None:
        settings = get_settings()
        _login_throttle = FailureThrottle(
            settings.login_max_failures, settings.login_failure_window_seconds
        )
    return _login_throttle


def reset_login_throttle() -> None:
    global _login_throttle, _device_key_cache
    _login_throttle = None
    _device_key_cache = None
    account_mail.reset_mail_throttle()


@router.post("/login", response_model=AuthResponse, responses=errors(401, 429))
def login(
    payload: Credentials,
    request: Request,
    response: Response,
    session: Session = Depends(get_db),
) -> AuthResponse:
    email = payload.email.strip().lower()
    throttle = get_login_throttle()
    user = session.scalar(select(User).where(User.email == email))
    device = _trusted_device(request, user)
    key = ("device", email, device) if device else ("email", email)
    wait_seconds = throttle.retry_after(key)
    if wait_seconds:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many failed login attempts, try again later",
            headers={"Retry-After": str(wait_seconds)},
        )

    if user is None:
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        authenticated = False
    else:
        authenticated = verify_password(payload.password, user.password_hash)
    if user is None or not authenticated:
        throttle.record_failure(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    throttle.reset(key)

    token = generate_token()
    user.token_hash = token_hash(token)
    session.commit()
    _remember_device(request, response, user)
    return _start_session(request, response, user, token)


def check_account_password(user: User, password: str | None) -> None:
    """Re-authentication for sensitive account actions, throttled.

    Changing the password and deleting the account ask for the current
    password. Without a throttle, a stolen session cookie would turn these
    endpoints into an unlimited password-guessing oracle (the password may
    be reused elsewhere), so wrong answers count against a per-account
    bucket with the login limits. A wrong password is 403, not 401: the
    session itself is valid, and 401 makes the dashboard sign the user out.
    """
    throttle = get_login_throttle()
    key = ("reauth", user.id)
    wait_seconds = throttle.retry_after(key)
    if wait_seconds:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many wrong passwords, try again later",
            headers={"Retry-After": str(wait_seconds)},
        )
    if not (password and verify_password(password, user.password_hash)):
        throttle.record_failure(key)
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "wrong_password", "message": "wrong password"},
        )
    throttle.reset(key)


@router.post("/password", response_model=AuthResponse, responses=errors(401, 403, 409, 429))
def change_password(
    payload: PasswordChange,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AuthResponse:
    """Set a new password after confirming the current one.

    The API token is rotated too, so every other browser, script and copied
    connect code that held the old session stops working - the point of
    changing a password after a suspected leak. This browser stays signed
    in with the new token. Telegram accounts have no password to change.
    When the server sends email, the owner gets a notice with a reset link.
    """
    if user.telegram_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "telegram_account", "message": "Telegram accounts have no password"},
        )
    check_account_password(user, payload.current_password)
    if len(payload.new_password) < _MIN_PASSWORD_LENGTH:
        raise HTTPException(422, f"password too short (minimum {_MIN_PASSWORD_LENGTH} characters)")
    if payload.new_password == payload.current_password:
        raise HTTPException(
            422, detail={"code": "same_password", "message": "choose a different password"}
        )
    token = generate_token()
    user.password_hash = hash_password(payload.new_password)
    user.token_hash = token_hash(token)
    session.commit()
    account_mail.queue_password_changed(background, user, payload.locale, utcnow())
    return _start_session(request, response, user, token)


@router.post("/token-login", response_model=AuthResponse, responses=errors(401))
def token_login(
    payload: TokenLogin,
    request: Request,
    response: Response,
    session: Session = Depends(get_db),
) -> AuthResponse:
    # Connect codes are pasted from Telegram, often with a stray space or
    # line break. Only the canonical form generate_token() issues - 64
    # lowercase hex characters - is looked up, and only that canonical value
    # becomes the session cookie; anything else is refused up front.
    token = payload.api_token.strip().lower()
    if not _TOKEN_FORMAT.fullmatch(token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid connect code")
    user = session.scalar(select(User).where(User.token_hash == token_hash(token)))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid connect code")
    return _start_session(request, response, user, token)


@router.get("/session", response_model=SessionOut, responses=errors(401))
def current_session(
    user: User = Depends(get_current_user), token: str = Depends(get_request_token)
) -> SessionOut:
    """Who is signed in, plus the CSRF token for this session.

    The dashboard cannot read its httpOnly cookie, so it asks here after a
    reload; a 401 means signed out.
    """
    return SessionOut(
        id=user.id,
        email=user.email,
        csrf_token=csrf_token_for(token),
        email_verified=account_mail.email_verified_flag(user),
    )


@router.get("/status", response_model=SessionStatus)
def session_status(
    token: str | None = Depends(get_optional_token), session: Session = Depends(get_db)
) -> SessionStatus:
    """Whether anyone is signed in, with the CSRF token if so: never a 401.

    The dashboard asks on every page load. GET /auth/session answers a
    visitor with 401, which browsers log as a failed request in the console
    of every public page; this answers `signed_in: false` instead. An
    unknown or revoked token is the same as none.
    """
    settings = get_settings()
    email_enabled = mail_enabled(settings)
    required = settings.require_verified_email
    user = find_user(session, token) if token else None
    if user is None or token is None:
        return SessionStatus(
            signed_in=False, email_enabled=email_enabled, email_verification_required=required
        )
    return SessionStatus(
        signed_in=True,
        id=user.id,
        email=user.email,
        csrf_token=csrf_token_for(token),
        email_verified=account_mail.email_verified_flag(user),
        email_enabled=email_enabled,
        email_verification_required=required,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, responses=errors(401, 403))
def logout(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    """Revoke the caller's token so it stops working everywhere.

    An account has a single active token, so this signs out every client
    that holds it: other browsers, API scripts and, for Telegram accounts,
    the bot (which re-registers on its next request). The new token is
    never returned; signing in again issues a fresh one.
    """
    user.token_hash = token_hash(generate_token())
    session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _end_session(request, response)
    return response


@router.post(
    "/telegram",
    response_model=AuthResponse,
    dependencies=[Depends(require_bot)],
    responses=errors(403, 409, 503),
)
def telegram_login(payload: TelegramLogin, session: Session = Depends(get_db)) -> AuthResponse:
    """Register-or-login used by the Telegram bot.

    Telegram ids are unique, so the bot can silently resume an account. The
    password is an unguessable random value; Telegram users never type it.
    The returned token doubles as the connect code shown in /start.
    """
    by_telegram_id = select(User).where(User.telegram_id == payload.telegram_id)
    token = generate_token()
    user = session.scalar(by_telegram_id)
    if user is None:
        user = User(
            email=f"tg-{payload.telegram_id}@{TELEGRAM_EMAIL_DOMAIN}",
            password_hash=hash_password(generate_token()),
            token_hash=token_hash(token),
            telegram_id=payload.telegram_id,
        )
        session.add(user)
        try:
            session.commit()
            return AuthResponse(id=user.id, email=user.email, api_token=token)
        except IntegrityError:
            # Two first messages from one Telegram user arrive together:
            # the other request created the account; resume it instead.
            session.rollback()
            user = session.scalar(by_telegram_id)
            if user is None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "the bot account email is already taken"
                ) from None
    user.token_hash = token_hash(token)
    session.commit()
    return AuthResponse(id=user.id, email=user.email, api_token=token)
