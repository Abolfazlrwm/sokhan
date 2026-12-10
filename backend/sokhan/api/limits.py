"""Plan-limit enforcement shared by the job and OpenAI-compatible routes.

Both upload paths must apply the same two gates in the same order:

1. the plan's **per-file duration cap** (free = 10 min) — needs the decoded
   or probed duration, so it runs after the file is on disk; callers clean
   the stored file up on rejection
2. the plan's **monthly allowance** — the file must fit in what is left
   after the completed usage *and* the minutes reserved by the user's
   queued/processing jobs (``sokhan.core.quota``); on Postgres the user row
   is locked first, so two concurrent uploads cannot both squeeze into the
   same remaining minutes

Both failures surface as an honest HTTP 402 with a machine-readable
`detail.code` (`file_too_long` / `quota_exceeded`) so the web dashboard and
the Telegram bot can show a targeted upgrade message.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from sokhan.config import get_settings
from sokhan.core.mail import mail_enabled
from sokhan.core.plans import Plan, plan_for_user
from sokhan.core.quota import QuotaExceededError, ensure_quota
from sokhan.models import User, utcnow


def ensure_verified_email(user: User) -> None:
    """403 ``email_unverified`` when REQUIRE_VERIFIED_EMAIL holds uploads.

    Without it, a throwaway address per free allowance is all it takes to
    multiply the free tier. Telegram accounts are exempt: Telegram already
    tied them to a phone number, and they have no address to confirm.
    """
    settings = get_settings()
    if not (settings.require_verified_email and mail_enabled(settings)):
        return
    if user.telegram_id is None and user.email_verified_at is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={
                "code": "email_unverified",
                "message": "confirm your email address before uploading",
            },
        )


def resolve_plan(user: User) -> Plan:
    """The user's effective plan right now (expired pro falls back to free)."""
    return plan_for_user(user, get_settings(), utcnow())


def ensure_monthly_quota(
    session: Session,
    user: User,
    plan: Plan,
    incoming_seconds: float = 0.0,
    *,
    lock: bool = True,
) -> None:
    """Admit ``incoming_seconds`` of new audio or raise a 402.

    Callers that go on to create a job must commit (or roll back) promptly:
    on Postgres the user row stays locked until then, serialising concurrent
    uploads of the same account. SQLite ignores the lock clause.

    ``lock=False`` is the advisory pre-check run before any byte is stored;
    the authoritative check repeats with the lock once the duration is known.
    """
    if lock:
        session.execute(select(User.id).where(User.id == user.id).with_for_update())
    try:
        ensure_quota(session, user.id, utcnow(), plan.monthly_minutes, incoming_seconds)
    except QuotaExceededError as exc:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "quota_exceeded",
                "plan": plan.code,
                "used_minutes": exc.used_minutes,
                "reserved_minutes": exc.reserved_minutes,
                "requested_minutes": exc.requested_minutes,
                "remaining_minutes": exc.remaining_minutes,
                "limit_minutes": exc.limit_minutes,
            },
        ) from exc


def ensure_file_cap(plan: Plan, duration_seconds: float | None) -> None:
    if duration_seconds is None:
        return
    minutes = duration_seconds / 60.0
    if minutes > plan.max_file_minutes:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "file_too_long",
                "plan": plan.code,
                "file_minutes": round(minutes, 1),
                "max_file_minutes": plan.max_file_minutes,
            },
        )
