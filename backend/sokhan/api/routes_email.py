"""Password reset and email verification (needs outgoing email, see core/mail).

- POST /auth/password/forgot mails a reset link. The answer is the same
  202 whether or not the address has an account (no account enumeration),
  the email goes out after the response (no timing difference), and each
  address gets at most MAIL_MAX_PER_ADDRESS_PER_HOUR emails (no inbox
  flooding; extra requests are accepted and dropped).
- POST /auth/password/reset sets the new password from a link. Links are
  stateless HMAC tokens bound to the current password hash
  (core/account_tokens), so a link works once and dies with any later
  password change. A reset signs every other session out (the API token
  rotates), signs this browser in, verifies the address - the owner just
  proved they read it - and clears the login lockout of that address.
- POST /auth/email/verify confirms the address from a verification link;
  it needs no session, so the link works in any browser.
- POST /auth/email/verify/resend sends a fresh verification link.
"""

from __future__ import annotations

import logging
import time
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sokhan.api import account_mail
from sokhan.api.deps import get_current_user
from sokhan.api.responses import errors
from sokhan.api.routes_auth import (
    _MAX_EMAIL_LENGTH,
    _MIN_PASSWORD_LENGTH,
    _device_key,
    _remember_device,
    _start_session,
    get_login_throttle,
)
from sokhan.auth import generate_token, hash_password, token_hash
from sokhan.config import get_settings
from sokhan.core import account_tokens, mail_templates
from sokhan.core.mail import mail_enabled
from sokhan.db import get_db
from sokhan.models import User, utcnow
from sokhan.schemas import Accepted, AuthResponse, EmailVerified, WellFormedText

logger = logging.getLogger("sokhan.auth")

router = APIRouter(prefix="/auth", tags=["auth"])


_MAIL_DISABLED = {"code": "mail_disabled", "message": "this server does not send email"}
_INVALID_LINK = {
    "code": "invalid_token",
    "message": "the link is invalid, expired or was already used",
}


class ForgotPassword(BaseModel):
    email: WellFormedText
    locale: Literal["fa", "en"] = "fa"


class ResetPassword(BaseModel):
    token: WellFormedText
    new_password: WellFormedText
    locale: Literal["fa", "en"] = "fa"


class VerifyEmail(BaseModel):
    token: WellFormedText


class ResendVerification(BaseModel):
    locale: Literal["fa", "en"] = "fa"


def _plausible_email(email: str) -> bool:
    """``local@domain.tld`` without whitespace; linear time, no regex."""
    if not email or len(email) > _MAX_EMAIL_LENGTH or any(char.isspace() for char in email):
        return False
    local, at, domain = email.rpartition("@")
    if not at or not local or "@" in local:
        return False
    name, dot, tld = domain.rpartition(".")
    return bool(dot and name and tld)


def _require_mail() -> None:
    if not mail_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_MAIL_DISABLED)


def _link_user(session: Session, token: str, purpose: str, binding_of) -> User:
    """The account a valid link of ``purpose`` names, or a 400."""
    token = token.strip()
    claims = account_tokens.read_claims(token, purpose, time.time())
    user = session.get(User, claims.user_id) if claims else None
    if user is None or not account_mail.has_mailbox(user):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=_INVALID_LINK)
    key = account_tokens.derive_key(_device_key())
    if not account_tokens.verify(key, token, binding_of(user)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=_INVALID_LINK)
    return user


@router.post(
    "/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Accepted,
    responses=errors(503, **{"503": "This server does not send email (`mail_disabled`)."}),
)
def forgot_password(
    payload: ForgotPassword,
    background: BackgroundTasks,
    session: Session = Depends(get_db),
) -> Accepted:
    """Email a password-reset link, if the address has a password account.

    Always 202 for a plausible address: the answer never says whether an
    account exists. Telegram accounts have no password and get nothing.
    """
    _require_mail()
    email = payload.email.strip().lower()
    if not _plausible_email(email):
        raise HTTPException(422, "invalid email address")
    user = session.scalar(select(User).where(User.email == email))
    if user is None or not account_mail.has_mailbox(user):
        return Accepted()
    if not account_mail.claim_mail_slot(email):
        logger.info("password reset mail suppressed: hourly limit for this address reached")
        return Accepted()
    minutes = get_settings().password_reset_ttl_minutes
    link = account_mail.reset_link(user, payload.locale, _device_key())
    account_mail.queue(
        background, mail_templates.password_reset(user.email, link, minutes, payload.locale)
    )
    return Accepted()


@router.post(
    "/password/reset",
    response_model=AuthResponse,
    responses=errors(
        400,
        **{"400": "The link is invalid, expired or was already used (`invalid_token`)."},
    ),
)
def reset_password(
    payload: ResetPassword,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    session: Session = Depends(get_db),
) -> AuthResponse:
    """Choose a new password from a reset link, and sign in with it."""
    user = _link_user(
        session,
        payload.token,
        account_tokens.PASSWORD_RESET,
        lambda account: account_tokens.password_binding(account.password_hash),
    )
    if len(payload.new_password) < _MIN_PASSWORD_LENGTH:
        raise HTTPException(422, f"password too short (minimum {_MIN_PASSWORD_LENGTH} characters)")
    token = generate_token()
    now = utcnow()
    user.password_hash = hash_password(payload.new_password)
    user.token_hash = token_hash(token)
    if user.email_verified_at is None:
        user.email_verified_at = now
    session.commit()
    # The owner is back in control: lift the lockout an attacker may have
    # caused on the shared (untrusted-device) bucket of this address.
    get_login_throttle().reset(("email", user.email))
    account_mail.queue_password_changed(background, user, payload.locale, now)
    _remember_device(request, response, user)
    return _start_session(request, response, user, token)


@router.post(
    "/email/verify",
    response_model=EmailVerified,
    responses=errors(
        400,
        **{"400": "The link is invalid, expired or for an earlier address (`invalid_token`)."},
    ),
)
def verify_email(payload: VerifyEmail, session: Session = Depends(get_db)) -> EmailVerified:
    """Confirm an address from a verification link (no session needed)."""
    user = _link_user(
        session, payload.token, account_tokens.VERIFY_EMAIL, lambda account: account.email
    )
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
        session.commit()
    return EmailVerified(email=user.email, email_verified=True)


@router.post(
    "/email/verify/resend",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Accepted,
    responses=errors(
        401,
        403,
        409,
        429,
        503,
        **{
            "409": "The address is already verified, or a Telegram account has none.",
            "503": "This server does not send email (`mail_disabled`).",
        },
    ),
)
def resend_verification(
    payload: ResendVerification,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
) -> Accepted:
    """Send a fresh verification link to the signed-in account's address."""
    _require_mail()
    if not account_mail.has_mailbox(user) or user.email_verified_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "nothing_to_verify", "message": "nothing to verify"},
        )
    if not account_mail.queue_verification(background, user, payload.locale, _device_key()):
        wait = account_mail.get_mail_throttle().retry_after(("mail", user.email.lower()))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many emails to this address, try again later",
            headers={"Retry-After": str(max(1, wait))},
        )
    return Accepted()
