"""Health, readiness, plans, quota and archive search endpoints.

``/healthz`` is pure liveness (the process answers). ``/readyz`` is the
readiness probe for orchestrators and the compose health check: it verifies
the database (reachable and on the schema revision this release needs),
upload storage and — when Celery is enabled — the broker, and answers 503
naming the failing dependency. Error details go to the log, not the client.
"""

import logging
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from sokhan import __version__
from sokhan.api.deps import get_current_user
from sokhan.api.limits import resolve_plan
from sokhan.api.responses import errors
from sokhan.api.serializers import job_to_out
from sokhan.config import get_settings
from sokhan.core.plans import active_plans
from sokhan.core.quota import get_quota_info
from sokhan.core.summary import summaries_available
from sokhan.core.transcribe import engine_name
from sokhan.db import get_db
from sokhan.models import User, utcnow
from sokhan.schemas import (
    HealthResponse,
    JobListResponse,
    PlanListResponse,
    PlanOut,
    QuotaResponse,
)
from sokhan.search import search_jobs

router = APIRouter(tags=["misc"])
logger = logging.getLogger(__name__)


def _check_database() -> str:
    from sokhan.db import get_engine
    from sokhan.migrate import current_revision, head_revision

    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
        if current_revision(connection) != head_revision():
            return "outdated_schema"
    return "ok"


def _check_storage() -> str:
    from sokhan.core.audio import audio_dir

    directory = audio_dir()
    probe = directory / ".readyz"
    probe.write_bytes(b"")
    probe.unlink()
    return "ok"


def _check_broker() -> str:
    from sokhan.worker.celery_app import celery_app

    with celery_app.connection_for_write() as connection:
        connection.ensure_connection(max_retries=1, timeout=2)
    return "ok"


class ReadinessOut(BaseModel):
    """Readiness of each dependency: `ok` or `unavailable`."""

    status: Literal["ready", "not_ready"]
    checks: dict[str, str]


@router.get(
    "/readyz",
    response_model=ReadinessOut,
    responses={503: {"model": ReadinessOut, "description": "a dependency is unavailable"}},
)
def readyz() -> JSONResponse:
    checks = {"database": _check_database, "storage": _check_storage}
    if get_settings().celery_enabled:
        checks["broker"] = _check_broker
    results: dict[str, str] = {}
    for name, check in checks.items():
        try:
            results[name] = check()
        except Exception:
            logger.warning("readiness check %s failed", name, exc_info=True)
            results[name] = "unavailable"
    ready = all(value == "ok" for value in results.values())
    return JSONResponse(
        {"status": "ready" if ready else "not_ready", "checks": results},
        status_code=200 if ready else 503,
    )


@router.get("/healthz", response_model=HealthResponse)
def healthz() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        version=__version__,
        whisper_model=engine_name(settings),
        celery_enabled=settings.celery_enabled,
    )


@router.get("/plans", response_model=PlanListResponse)
def plans() -> PlanListResponse:
    """The public plan catalogue — no auth, clients render upgrade screens."""
    return PlanListResponse(
        plans=[PlanOut(**asdict(plan)) for plan in active_plans(get_settings())]
    )


@router.get("/quota", response_model=QuotaResponse, responses=errors(401))
def quota(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> QuotaResponse:
    plan = resolve_plan(user)
    info = get_quota_info(session, user.id, utcnow(), plan.monthly_minutes)
    return QuotaResponse(
        plan=plan.code,
        plan_expires_at=user.plan_expires_at,
        max_file_minutes=plan.max_file_minutes,
        limit_minutes=info.limit_minutes,
        used_minutes=info.used_minutes,
        reserved_minutes=info.reserved_minutes,
        remaining_minutes=info.remaining_minutes,
        month=info.month,
        summary_available=summaries_available(),
    )


@router.get("/search", response_model=JobListResponse, responses=errors(401))
def search(
    q: str = Query("", max_length=200),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobListResponse:
    jobs = search_jobs(session, user.id, q)
    return JobListResponse(items=[job_to_out(job) for job in jobs], total=len(jobs))
