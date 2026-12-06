"""Celery task wrapper, the enqueue helper and orphaned-job recovery.

When CELERY_ENABLED=false the API runs the pipeline in a daemon thread so a
single `uvicorn` process can serve the full product without Redis. That mode
is meant for development and tiny self-hosted setups; production should run
the Celery worker.

Crash safety (audit COR-04): the task is acknowledged only after it returns
(``task_acks_late``) and redelivered when the worker process dies
(``task_reject_on_worker_lost``); ``process_job`` claims the row with a
compare-and-set, so a redelivery takes over only a job whose heartbeat went
stale. On worker start (and API start in inline mode) every queued job and
every stale processing job is enqueued again — this also recovers messages
lost when Redis restarted without persistence.
"""

import logging
import threading
from datetime import timedelta

from celery.signals import worker_ready
from sqlalchemy import and_, or_, select

from sokhan.config import get_settings
from sokhan.core.retention import safe_purge
from sokhan.db import session_scope
from sokhan.models import Job, JobStatus, utcnow
from sokhan.worker.celery_app import celery_app
from sokhan.worker.pipeline import process_job

logger = logging.getLogger(__name__)


@celery_app.task(name="sokhan.process_job")
def process_job_task(job_id: str) -> str:
    status = process_job(job_id)
    safe_purge()
    return status


def enqueue_job(job_id: str) -> None:
    """Hand a job to Celery, or run it inline when Celery is disabled."""
    if get_settings().celery_enabled:
        process_job_task.delay(job_id)
    else:
        thread = threading.Thread(
            target=process_job, args=(job_id,), name=f"sokhan-job-{job_id}", daemon=True
        )
        thread.start()


def orphaned_job_ids() -> list[str]:
    """Queued jobs plus processing jobs whose worker stopped heartbeating."""
    stale_before = utcnow() - timedelta(seconds=get_settings().job_stale_seconds)
    with session_scope() as session:
        return list(
            session.scalars(
                select(Job.id)
                .where(
                    or_(
                        Job.status == JobStatus.queued.value,
                        and_(
                            Job.status == JobStatus.processing.value,
                            or_(Job.heartbeat_at.is_(None), Job.heartbeat_at < stale_before),
                        ),
                    )
                )
                .order_by(Job.created_at)
            )
        )


def recover_orphaned_jobs() -> list[str]:
    """Enqueue every orphaned job again; duplicates are no-ops by design."""
    job_ids = orphaned_job_ids()
    for job_id in job_ids:
        enqueue_job(job_id)
    if job_ids:
        logger.warning("re-enqueued %d orphaned job(s)", len(job_ids))
    return job_ids


@worker_ready.connect
def _recover_on_worker_start(**_: object) -> None:
    try:
        recover_orphaned_jobs()
    except Exception:  # pragma: no cover - recovery must never stop the worker
        logger.exception("orphaned-job recovery failed")
    safe_purge()
