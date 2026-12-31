"""FastAPI application entrypoint.

`create_app()` keeps the factory pattern so tests can build a fresh app per
test. The database schema is migrated to the Alembic head on startup
(``AUTO_MIGRATE``); the transcription engine loads lazily on first use.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from sokhan import __version__
from sokhan.api.body_limit import MULTIPART_OVERHEAD_BYTES, BodySizeLimitMiddleware
from sokhan.api.security_headers import SecurityHeadersMiddleware
from sokhan.config import get_settings
from sokhan.core.audio import StorageUnavailableError, audio_dir
from sokhan.core.mail import check_mail_settings, describe_mail_settings
from sokhan.core.transcribe import engine_name
from sokhan.db import configure, create_all, get_engine
from sokhan.observability import (
    Metrics,
    RequestContextMiddleware,
    configure_logging,
    metrics_router,
)

logger = logging.getLogger("sokhan")


def _require_current_schema() -> None:
    """With AUTO_MIGRATE=false, refuse to serve on an outdated schema."""
    from sokhan.migrate import current_revision, head_revision

    with get_engine().connect() as connection:
        current = current_revision(connection)
    head = head_revision()
    if current != head:
        raise RuntimeError(
            f"database schema is at revision {current!r}, this release needs {head!r}: "
            "run `alembic -c alembic.ini upgrade head` or set AUTO_MIGRATE=true"
        )


def _printable(value: object) -> str:
    """Text that is always encodable as UTF-8 (unpaired surrogates become '?')."""
    return str(value).encode("utf-8", "replace").decode("utf-8")


def validation_error_body(exc: RequestValidationError) -> dict:
    """Where and why a request failed validation - never what it contained.

    FastAPI's default 422 echoes every offending value (``input``), so a
    malformed sign-in body came back with its password in the response,
    and a value that is not encodable as UTF-8 (an unpaired surrogate)
    crashed the error response itself with a 500.
    """
    return {
        "detail": [
            {
                "loc": [
                    part if isinstance(part, int) else _printable(part) for part in error["loc"]
                ],
                "msg": _printable(error["msg"]),
                "type": _printable(error["type"]),
            }
            for error in exc.errors()
        ]
    }


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    # Inconsistent mail settings (credentials over plain text, a required
    # verification nobody could complete) stop the start, loudly.
    check_mail_settings(settings)
    metrics = Metrics(__version__, engine_name(settings)) if settings.metrics_enabled else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure()
        if settings.auto_migrate:
            create_all()
        else:
            _require_current_schema()
        try:
            audio_dir()
        except OSError as exc:
            logger.error(
                "DATA_DIR is not writable (%s) - uploads will fail with 503 until "
                "it is; in Docker check the volume is owned by the app user",
                exc,
            )
        if not settings.celery_enabled:
            logger.warning(
                "CELERY_ENABLED=false - jobs run inline in the API process; "
                "set it to true and run the worker in production"
            )
            # Inline jobs die with the process: pick up whatever the last
            # run left queued or half-done.
            from sokhan.worker.tasks import recover_orphaned_jobs

            recover_orphaned_jobs()
        if settings.engine == "tinyasr" and not os.path.isfile(settings.tinyasr_library):
            logger.error(
                "ENGINE=tinyasr but TINYASR_LIBRARY (%r) is not a file: transcription fails "
                "until it names libtinyasr (backend/scripts/build_tinyasr.sh; the API image "
                "ships it) or ENGINE=whisper is set",
                settings.tinyasr_library,
            )
        logger.info(describe_mail_settings(settings))
        from sokhan.core.retention import safe_purge

        safe_purge()
        yield

    app = FastAPI(
        title="Sokhan API",
        description="Persian-first speech-to-text: transcripts, summaries and exports.",
        version=__version__,
        lifespan=lifespan,
        license_info={
            "name": "PolyForm Noncommercial 1.0.0",
            "url": "https://github.com/Abolfazlrwm/sokhan/blob/main/LICENSE",
        },
    )
    # Browsers only hit the API from the web app, so the default is the
    # local dev front-end instead of a wildcard. Deployments set
    # SOKHAN_CORS_ORIGINS (comma-separated) to the real public origins.
    cors_origins = [
        origin.strip()
        for origin in os.getenv("SOKHAN_CORS_ORIGINS", "").split(",")
        if origin.strip()
    ] or ["http://localhost:3000", "http://127.0.0.1:3000"]
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_body_bytes=settings.max_upload_mb * 1024 * 1024 + MULTIPART_OVERHEAD_BYTES,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        # The dashboard's session cookie rides on credentialed requests; the
        # origins above are an explicit list, never a wildcard.
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # Retry-After lets a cross-origin dashboard say how long a login
        # lockout (429) or an unavailable queue (503) lasts.
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    # Caching and sniffing protection on every response, errors included.
    app.add_middleware(SecurityHeadersMiddleware)
    # Outermost: every response (errors and CORS preflights included) carries
    # the request id, and latency covers the whole stack.
    app.add_middleware(RequestContextMiddleware, metrics=metrics, access_log=settings.access_log)

    from sokhan.api import (
        routes_account,
        routes_admin,
        routes_auth,
        routes_email,
        routes_jobs,
        routes_misc,
        routes_openai,
    )

    app.include_router(routes_auth.router)
    app.include_router(routes_email.router)
    app.include_router(routes_jobs.router)
    app.include_router(routes_misc.router)
    app.include_router(routes_openai.router)
    app.include_router(routes_admin.router)
    app.include_router(routes_account.router)
    if metrics is not None:
        app.include_router(metrics_router(metrics, settings.metrics_token))

    @app.exception_handler(RequestValidationError)
    async def request_validation_failed(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content=validation_error_body(exc))

    @app.exception_handler(StorageUnavailableError)
    async def storage_unavailable(request: Request, exc: StorageUnavailableError) -> JSONResponse:
        logger.error("upload storage failed for %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "upload storage is unavailable, try again later"},
        )

    @app.get("/")
    def root() -> dict:
        return {"name": "Sokhan API", "version": __version__, "docs": "/docs"}

    return app


app = create_app()
