"""Observability: request IDs, structured logs and Prometheus metrics.

Three independent pieces, all off the hot path:

- **Request IDs.** Every HTTP request gets an id - the caller's
  ``X-Request-ID`` when it is a safe token, a fresh one otherwise. It is
  echoed in the response header and attached to every log record emitted
  while the request is handled, so a user-reported error can be traced to
  the exact log lines.
- **Logs.** ``LOG_FORMAT=json`` switches the ``sokhan`` loggers to one JSON
  object per line (timestamp, level, logger, message, request id, extra
  fields, traceback) for log shippers; ``text`` (default) stays human
  readable. ``ACCESS_LOG=true`` adds one structured line per request with
  status and duration.
- **Metrics.** ``METRICS_ENABLED=true`` exposes ``GET /metrics`` in the
  Prometheus text format, optionally behind ``METRICS_TOKEN`` (bearer).
  HTTP series are labelled with the *route template* (``/jobs/{job_id}``),
  never the raw path, so job ids cannot explode the cardinality. Job and
  usage series are read from the database at scrape time, which makes them
  correct across the API and any number of Celery workers.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import Iterator
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    generate_latest,
)
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily
from prometheus_client.registry import Collector
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sokhan.auth import secrets_equal

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_request_id: ContextVar[str | None] = ContextVar("sokhan_request_id", default=None)

# Attributes every LogRecord has; anything else was passed via `extra=`.
_STANDARD_RECORD_KEYS = frozenset(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "x", None, None))
) | {"message", "asctime", "request_id"}


def current_request_id() -> str | None:
    return _request_id.get()


def _accept_request_id(raw: str | None) -> str:
    if raw and _SAFE_REQUEST_ID.match(raw):
        return raw
    return uuid.uuid4().hex


# --- logging ------------------------------------------------------------------


class RequestIdFilter(logging.Filter):
    """Stamp the active request id (or "-") on every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id.get() or "-"
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line; extra= fields are kept as top-level keys."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None)
        if request_id and request_id != "-":
            payload["request_id"] = request_id
        for key, value in vars(record).items():
            if key not in _STANDARD_RECORD_KEYS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


_HANDLER_MARK = "_sokhan_handler"


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    """Install one handler on the ``sokhan`` logger tree (idempotent).

    Only Sokhan's own loggers are touched - uvicorn and Celery keep their
    configuration - and calling it again replaces the handler instead of
    stacking a second one.
    """
    logger = logging.getLogger("sokhan")
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            logger.removeHandler(handler)
    handler = logging.StreamHandler()
    setattr(handler, _HANDLER_MARK, True)
    handler.addFilter(RequestIdFilter())
    if fmt.lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
        )
    logger.addHandler(handler)
    logger.setLevel(level.upper())
    logger.propagate = False


# --- metrics ------------------------------------------------------------------


class DatabaseCollector(Collector):
    """Job, queue and usage series computed from the database per scrape."""

    def collect(self) -> Iterator[Any]:
        from sqlalchemy import func, select

        from sokhan.core.plans import as_aware
        from sokhan.db import session_scope
        from sokhan.models import Job, JobStatus, Usage, User, utcnow

        jobs = GaugeMetricFamily("sokhan_jobs", "Jobs by status.", labels=["status"])
        oldest = GaugeMetricFamily(
            "sokhan_queue_oldest_job_age_seconds",
            "Age of the oldest queued job (0 when the queue is empty).",
        )
        audio = CounterMetricFamily(
            "sokhan_transcribed_audio_seconds",
            "Audio seconds transcribed and billed against quotas, all time.",
        )
        users = GaugeMetricFamily("sokhan_users", "Registered accounts.")
        with session_scope() as session:
            rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
            counts: dict[str, int] = {status: int(count) for status, count in rows}
            for status in JobStatus:
                jobs.add_metric([status.value], float(counts.get(status.value, 0)))
            # queued_at, not created_at: a retried week-old job has waited
            # seconds, not a week (rows before migration 0009 fall back).
            first_queued = session.scalar(
                select(func.min(func.coalesce(Job.queued_at, Job.created_at))).where(
                    Job.status == JobStatus.queued.value
                )
            )
            queued_since = as_aware(first_queued)
            age = (utcnow() - queued_since).total_seconds() if queued_since else 0.0
            oldest.add_metric([], max(0.0, age))
            audio.add_metric(
                [], float(session.scalar(select(func.coalesce(func.sum(Usage.seconds), 0.0))) or 0)
            )
            users.add_metric([], float(session.scalar(select(func.count()).select_from(User)) or 0))
        yield from (jobs, oldest, audio, users)


class Metrics:
    """The per-app registry (one per app, so tests can build many apps)."""

    def __init__(self, version: str, whisper_model: str) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        PlatformCollector(registry=self.registry)
        self.requests = Counter(
            "sokhan_http_requests",
            "HTTP requests by method, route template and status code.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.latency = Histogram(
            "sokhan_http_request_duration_seconds",
            "HTTP request latency by method and route template.",
            ["method", "route"],
            buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300),
            registry=self.registry,
        )
        build = GaugeMetricFamily(
            "sokhan_build_info",
            "Build and engine information.",
            labels=["version", "whisper_model"],
        )
        build.add_metric([version, whisper_model], 1.0)

        class _Build(Collector):
            def collect(self) -> Iterator[Any]:
                yield build

        self.registry.register(_Build())
        self.registry.register(DatabaseCollector())


def _route_template(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


class RequestContextMiddleware:
    """Request id, optional access log and HTTP metrics in one pass."""

    def __init__(self, app: ASGIApp, metrics: Metrics | None = None, access_log: bool = False):
        self.app = app
        self.metrics = metrics
        self.access_log = access_log
        self.logger = logging.getLogger("sokhan.access")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        raw = headers.get(REQUEST_ID_HEADER.lower().encode())
        request_id = _accept_request_id(raw.decode("latin-1") if raw else None)
        token = _request_id.set(request_id)
        started = time.perf_counter()
        status_code = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                message.setdefault("headers", [])
                message["headers"] = list(message["headers"]) + [
                    (REQUEST_ID_HEADER.lower().encode(), request_id.encode())
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - started
            route = _route_template(scope)
            method = scope.get("method", "GET")
            if self.metrics is not None and route != "/metrics":
                self.metrics.requests.labels(method, route, str(status_code)).inc()
                self.metrics.latency.labels(method, route).observe(elapsed)
            if self.access_log:
                self.logger.info(
                    "%s %s %s %.1fms",
                    method,
                    scope.get("path", ""),
                    status_code,
                    elapsed * 1000,
                    extra={
                        "http_method": method,
                        "http_route": route,
                        "http_status": status_code,
                        "duration_ms": round(elapsed * 1000, 1),
                    },
                )
            _request_id.reset(token)


def metrics_router(metrics: Metrics, token: str) -> APIRouter:
    router = APIRouter()

    @router.get("/metrics", include_in_schema=False)
    def scrape(request: Request, authorization: str | None = Header(default=None)) -> Response:
        if token:
            expected = f"Bearer {token}"
            if authorization is None or not secrets_equal(authorization, expected):
                raise HTTPException(401, "metrics token required")
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    return router
