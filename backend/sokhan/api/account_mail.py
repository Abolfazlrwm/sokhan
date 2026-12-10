"""The account emails the API sends, and the links inside them.

Shared by the sign-up / password routes (``routes_auth``) and the recovery
and verification routes (``routes_email``). Links always point at the
configured ``WEB_BASE_URL`` - never at the request's Host header, which an
attacker controls (password-reset poisoning). The token travels in the URL
fragment (``#token=...``): browsers never send a fragment to any server,
so it cannot end up in access logs or a Referer header.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Literal

from fastapi import BackgroundTasks

from sokhan.config import get_settings
from sokhan.core import account_tokens, mail_templates
from sokhan.core.mail import OutgoingMail, deliver_quietly, mail_enabled
from sokhan.core.throttle import FailureThrottle
from sokhan.models import User

Locale = Literal["fa", "en"]

_MAIL_WINDOW_SECONDS = 3600
_mail_throttle: FailureThrottle | None = None


def get_mail_throttle() -> FailureThrottle:
    """Emails sent per address per hour (``MAIL_MAX_PER_ADDRESS_PER_HOUR``)."""
    global _mail_throttle
    if _mail_throttle is None:
        _mail_throttle = FailureThrottle(
            get_settings().mail_max_per_address_per_hour, _MAIL_WINDOW_SECONDS
        )
    return _mail_throttle


def reset_mail_throttle() -> None:
    global _mail_throttle
    _mail_throttle = None


def has_mailbox(user: User) -> bool:
    """Telegram accounts carry a synthetic address nobody can read."""
    return user.telegram_id is None


def email_verified_flag(user: User) -> bool | None:
    return (user.email_verified_at is not None) if has_mailbox(user) else None


def web_link(locale: Locale, page: str, token: str | None = None) -> str:
    base = get_settings().web_base_url.rstrip("/")
    link = f"{base}/{locale}/{page}"
    return f"{link}#token={token}" if token else link


def _expiry(seconds: int) -> int:
    return int(time.time()) + seconds


def reset_link(user: User, locale: Locale, server_secret: bytes) -> str:
    settings = get_settings()
    token = account_tokens.issue(
        account_tokens.derive_key(server_secret),
        account_tokens.PASSWORD_RESET,
        user.id,
        account_tokens.password_binding(user.password_hash),
        _expiry(settings.password_reset_ttl_minutes * 60),
    )
    return web_link(locale, "reset-password", token)


def verification_link(user: User, locale: Locale, server_secret: bytes) -> str:
    settings = get_settings()
    token = account_tokens.issue(
        account_tokens.derive_key(server_secret),
        account_tokens.VERIFY_EMAIL,
        user.id,
        user.email,
        _expiry(settings.email_verification_ttl_hours * 3600),
    )
    return web_link(locale, "verify-email", token)


def claim_mail_slot(email: str) -> bool:
    """Count one email to ``email``; False once its hourly allowance is used."""
    throttle = get_mail_throttle()
    key = ("mail", email.lower())
    if throttle.retry_after(key):
        return False
    throttle.record_failure(key)
    return True


def queue(background: BackgroundTasks, mail: OutgoingMail) -> None:
    background.add_task(deliver_quietly, mail)


def queue_verification(
    background: BackgroundTasks, user: User, locale: Locale, server_secret: bytes
) -> bool:
    """Send the verification link unless mail is off or the address is throttled."""
    if not (mail_enabled() and has_mailbox(user) and claim_mail_slot(user.email)):
        return False
    hours = get_settings().email_verification_ttl_hours
    link = verification_link(user, locale, server_secret)
    queue(background, mail_templates.verify_email(user.email, link, hours, locale))
    return True


def queue_password_changed(
    background: BackgroundTasks, user: User, locale: Locale, when: datetime
) -> None:
    """Security notice after any password change. Not throttled: it is rare
    and the owner must hear about every one."""
    if not (mail_enabled() and has_mailbox(user)):
        return
    recovery = web_link(locale, "forgot-password")
    queue(background, mail_templates.password_changed(user.email, when, recovery, locale))
