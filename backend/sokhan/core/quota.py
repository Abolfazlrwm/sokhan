"""Monthly per-user usage accounting and quota enforcement.

Usage rows are appended when a transcription finishes; the quota is the sum
of the current calendar month **plus the work already reserved** by the
user's queued and processing jobs. Without the reservation a free user
could queue any number of files while the recorded usage was still zero,
because usage only lands when a job completes (audit SEC-02).

A new upload is admitted only if it fits in what is left:
``used + reserved + incoming <= limit``. Exceeding the limit raises
`QuotaExceededError`, which the API surfaces as an honest HTTP 402.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sokhan.models import Job, JobStatus, Usage

# Jobs whose duration is reserved against the allowance until they finish.
_PENDING_STATUSES = (JobStatus.queued.value, JobStatus.processing.value)


class QuotaExceededError(Exception):
    def __init__(
        self,
        used_minutes: float,
        limit_minutes: int,
        reserved_minutes: float = 0.0,
        requested_minutes: float = 0.0,
    ) -> None:
        self.used_minutes = used_minutes
        self.limit_minutes = limit_minutes
        self.reserved_minutes = reserved_minutes
        self.requested_minutes = requested_minutes
        self.remaining_minutes = round(max(0.0, limit_minutes - used_minutes - reserved_minutes), 2)
        super().__init__(
            f"monthly quota exceeded: {used_minutes:.1f} used + {reserved_minutes:.1f} "
            f"reserved + {requested_minutes:.1f} requested > {limit_minutes} minutes"
        )


@dataclass(frozen=True)
class QuotaInfo:
    limit_minutes: int
    used_minutes: float
    remaining_minutes: float
    month: str  # e.g. "2026-11"
    # Minutes held by queued/processing jobs; already excluded from
    # remaining_minutes so the dashboard never promises time it cannot give.
    reserved_minutes: float = 0.0


def month_key(moment: datetime) -> str:
    return moment.strftime("%Y-%m")


def month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def used_seconds_in_month(session: Session, user_id: str, moment: datetime) -> float:
    total = session.scalar(
        select(func.coalesce(func.sum(Usage.seconds), 0.0)).where(
            Usage.user_id == user_id, Usage.created_at >= month_start(moment)
        )
    )
    return float(total or 0.0)


def reserved_seconds(session: Session, user_id: str) -> float:
    """Audio seconds of the user's jobs that are queued or still running.

    Their usage is recorded only on completion, so until then the probed
    duration stands in as a reservation. Failed jobs release it.
    """
    total = session.scalar(
        select(func.coalesce(func.sum(Job.duration_seconds), 0.0)).where(
            Job.user_id == user_id, Job.status.in_(_PENDING_STATUSES)
        )
    )
    return float(total or 0.0)


def get_quota_info(
    session: Session, user_id: str, moment: datetime, limit_minutes: int
) -> QuotaInfo:
    used_minutes = used_seconds_in_month(session, user_id, moment) / 60.0
    reserved_minutes = reserved_seconds(session, user_id) / 60.0
    remaining = max(0.0, float(limit_minutes) - used_minutes - reserved_minutes)
    return QuotaInfo(
        limit_minutes=limit_minutes,
        used_minutes=round(used_minutes, 2),
        remaining_minutes=round(remaining, 2),
        month=month_key(moment),
        reserved_minutes=round(reserved_minutes, 2),
    )


def ensure_quota(
    session: Session,
    user_id: str,
    moment: datetime,
    limit_minutes: int,
    incoming_seconds: float = 0.0,
) -> QuotaInfo:
    """Return current quota info, or raise QuotaExceededError.

    Rejects when the allowance is already exhausted, or when the incoming
    file (``incoming_seconds``) does not fit in what is left after the
    completed usage and the pending reservations.
    """
    used_minutes = used_seconds_in_month(session, user_id, moment) / 60.0
    reserved_minutes = reserved_seconds(session, user_id) / 60.0
    requested_minutes = max(0.0, incoming_seconds) / 60.0
    committed = used_minutes + reserved_minutes
    # A hair of tolerance so float noise in probed durations never rejects
    # a file that fits exactly.
    if committed >= limit_minutes or committed + requested_minutes > limit_minutes + 1e-6:
        raise QuotaExceededError(
            round(used_minutes, 2),
            limit_minutes,
            reserved_minutes=round(reserved_minutes, 2),
            requested_minutes=round(requested_minutes, 2),
        )
    return QuotaInfo(
        limit_minutes=limit_minutes,
        used_minutes=round(used_minutes, 2),
        remaining_minutes=round(max(0.0, limit_minutes - committed), 2),
        month=month_key(moment),
        reserved_minutes=round(reserved_minutes, 2),
    )


def record_usage(session: Session, user_id: str, job_id: str | None, seconds: float) -> Usage:
    """Append a usage record and return it. The caller is responsible for committing."""
    usage = Usage(user_id=user_id, job_id=job_id, seconds=max(0.0, float(seconds)))
    session.add(usage)
    return usage
