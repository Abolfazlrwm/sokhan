"""Celery task wrapper, the enqueue helper and orphaned-job recovery.

When CELERY_ENABLED=false the API runs the pipeline in a daemon thread so a
single `uvicorn` process can serve the full product without Redis. That mode
is meant for development and tiny self-hosted setups; production should run
the Celery worker.

Crash safety (ADR 0006): the task is acknowledged only after
it returns (``task_acks_late``) and redelivered when the worker process dies
(``task_reject_on_worker_lost``); ``process_job`` claims the row with a
compare-and-set, so a redelivery takes over only a job whose heartbeat went
stale. Two recovery paths publish orphaned jobs again:

- on worker start (and API start in inline mode) every queued job and every
  stale processing job is published — this recovers messages lost when
  Redis restarted without persistence;
- while a Celery worker runs, a sweep every ``JOB_SWEEP_INTERVAL_SECONDS``
  republishes jobs whose last publication is older than
  ``JOB_STALE_SECONDS`` — this recovers a message the broker accepted and
  then lost while every worker kept running. The publication timestamp is
  moved by compare-and-set first, so several workers sweeping at once
  publish a job once, and a long legitimate backlog is republished at most
  once per ``JOB_STALE_SECONDS``, not every period.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from celery.signals import worker_ready, worker_shutdown
from sqlalchemy import ColumnElement, and_, func, or_, select, update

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


def _process_inline(job_id: str) -> None:
    # Inline mode has no worker hooks, so this is where the retention window
    # is enforced while the API keeps running.
    process_job(job_id)
    safe_purge()


def enqueue_job(job_id: str) -> None:
    """Hand a job to Celery, or run it inline when Celery is disabled."""
    if get_settings().celery_enabled:
        process_job_task.delay(job_id)
    else:
        thread = threading.Thread(
            target=_process_inline, args=(job_id,), name=f"sokhan-job-{job_id}", daemon=True
        )
        thread.start()


def _stale_cutoff(now: datetime) -> datetime:
    return now - timedelta(seconds=get_settings().job_stale_seconds)


def _orphaned(stale_before: datetime) -> ColumnElement[bool]:
    """Queued jobs plus processing jobs whose worker stopped heartbeating."""
    return or_(
        Job.status == JobStatus.queued.value,
        and_(
            Job.status == JobStatus.processing.value,
            or_(Job.heartbeat_at.is_(None), Job.heartbeat_at < stale_before),
        ),
    )


def _last_published() -> ColumnElement[Any]:
    # Rows from before migration 0009 carry neither timestamp.
    return func.coalesce(Job.published_at, Job.queued_at, Job.created_at)


def orphaned_jobs(published_before: datetime | None = None) -> list[tuple[str, datetime]]:
    """``(id, last publication)`` of orphaned jobs, oldest first.

    With ``published_before`` only jobs last published before that moment.
    """
    condition = _orphaned(_stale_cutoff(utcnow()))
    if published_before is not None:
        condition = and_(condition, _last_published() < published_before)
    with session_scope() as session:
        rows = session.execute(
            select(Job.id, _last_published()).where(condition).order_by(Job.created_at)
        ).all()
        return [(job_id, last) for job_id, last in rows]


def orphaned_job_ids(published_before: datetime | None = None) -> list[str]:
    return [job_id for job_id, _ in orphaned_jobs(published_before)]


def _mark_published(job_id: str, now: datetime, published_before: datetime | None) -> bool:
    """Stamp ``published_at`` if the job is still orphaned; True if this caller may publish.

    With ``published_before`` the stamp is a compare-and-set: of several
    sweepers looking at the same job, exactly one moves the timestamp.
    """
    condition = and_(Job.id == job_id, _orphaned(_stale_cutoff(now)))
    if published_before is not None:
        condition = and_(condition, _last_published() < published_before)
    with session_scope() as session:
        result = session.connection().execute(update(Job).where(condition).values(published_at=now))
        return bool(result.rowcount)


def _republish(published_before: datetime | None) -> list[str]:
    now = utcnow()
    published: list[str] = []
    for job_id, previous in orphaned_jobs(published_before):
        if not _mark_published(job_id, now, published_before):
            continue  # claimed, finished or republished by someone else meanwhile
        try:
            enqueue_job(job_id)
        except Exception:
            # Broker down: put the old publication time back so the next
            # pass tries again, and stop - the rest would fail the same way.
            with session_scope() as session:
                session.connection().execute(
                    update(Job)
                    .where(Job.id == job_id, Job.published_at == now)
                    .values(published_at=previous)
                )
            logger.exception("could not republish orphaned job %s", job_id)
            break
        published.append(job_id)
    return published


def recover_orphaned_jobs() -> list[str]:
    """Publish every orphaned job again; duplicates are no-ops by design."""
    job_ids = _republish(published_before=None)
    if job_ids:
        logger.warning("re-enqueued %d orphaned job(s)", len(job_ids))
    return job_ids


def sweep_orphaned_jobs() -> list[str]:
    """Republish orphaned jobs not published within ``JOB_STALE_SECONDS``."""
    job_ids = _republish(published_before=_stale_cutoff(utcnow()))
    if job_ids:
        logger.warning("orphan sweep republished %d job(s)", len(job_ids))
    return job_ids


class OrphanSweeper:
    """Runs ``sweep`` every ``interval`` seconds in a daemon thread until stopped."""

    def __init__(self, interval: float, sweep: Callable[[], object] = sweep_orphaned_jobs):
        self.interval = interval
        self._sweep = sweep
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="sokhan-orphan-sweep", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stopped.wait(self.interval):
            try:
                self._sweep()
            except Exception:
                # A database or broker outage must not end the sweeper.
                logger.exception("orphan sweep failed")


_sweeper: OrphanSweeper | None = None


@worker_ready.connect
def _recover_on_worker_start(**_: object) -> None:
    global _sweeper
    try:
        recover_orphaned_jobs()
    except Exception:  # pragma: no cover - recovery must never stop the worker
        logger.exception("orphaned-job recovery failed")
    safe_purge()
    interval = get_settings().job_sweep_interval_seconds
    if interval > 0 and _sweeper is None:
        _sweeper = OrphanSweeper(interval)
        _sweeper.start()


@worker_shutdown.connect
def _stop_sweeper(**_: object) -> None:
    global _sweeper
    if _sweeper is not None:
        _sweeper.stop()
        _sweeper = None
