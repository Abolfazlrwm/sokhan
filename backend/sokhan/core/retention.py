"""Audio retention: remove stored recordings of finished jobs after N days.

Recordings are the most sensitive data Sokhan holds, and once a job has
finished they are only needed to retry it. The audio of completed and failed
jobs older than ``AUDIO_RETENTION_DAYS`` (7 by default, 0 turns the purge
off) is deleted; transcripts, segments and usage stay. The purge is cheap and
idempotent and runs after every job (Celery or inline), when a worker
starts, when the API starts in inline mode, and on demand
(``python -m sokhan.cli purge-audio``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select

from sokhan.config import get_settings
from sokhan.core.audio import delete_audio
from sokhan.db import session_scope
from sokhan.models import Job, JobStatus, utcnow

logger = logging.getLogger(__name__)

_FINISHED = (JobStatus.completed.value, JobStatus.failed.value)


def expired_audio_jobs(cutoff: datetime, limit: int) -> list[tuple[str, str]]:
    with session_scope() as session:
        rows = session.execute(
            select(Job.id, Job.stored_path)
            .where(
                Job.status.in_(_FINISHED),
                Job.audio_deleted_at.is_(None),
                func.coalesce(Job.completed_at, Job.created_at) < cutoff,
            )
            .order_by(Job.created_at)
            .limit(limit)
        ).all()
    return [(job_id, path) for job_id, path in rows]


def purge_expired_audio(
    now: datetime | None = None, *, limit: int = 500, dry_run: bool = False
) -> int:
    """Delete expired recordings; returns how many jobs were (or would be) purged."""
    days = get_settings().audio_retention_days
    if days <= 0:
        return 0
    moment = now or utcnow()
    expired = expired_audio_jobs(moment - timedelta(days=days), limit)
    if dry_run or not expired:
        return len(expired)
    for _, path in expired:
        delete_audio(path)
    with session_scope() as session:
        for job_id, _ in expired:
            job = session.get(Job, job_id)
            if job is not None:
                job.audio_deleted_at = moment
    logger.info("retention: removed the audio of %d job(s) older than %d days", len(expired), days)
    return len(expired)


def safe_purge() -> None:
    """Purge without ever failing the caller (worker, startup hooks)."""
    try:
        purge_expired_audio()
    except Exception:  # pragma: no cover - housekeeping must never break a job
        logger.exception("audio retention purge failed")
