"""Shared fixtures: per-test database, API client and a seeded user.

Tests run on a throwaway SQLite file by default. Set
``SOKHAN_TEST_DATABASE_URL`` to the dedicated PostgreSQL control database
``sokhan_test`` to run against a real server. Each test gets a newly created
database, migrated to head. The control database's schema is never modified.
"""

import io
import os
import sys
import wave

import numpy as np
import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import sokhan.db as db  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from postgres_sandbox import temporary_database  # noqa: E402
from sokhan.auth import generate_token, hash_password, token_hash  # noqa: E402
from sokhan.main import create_app  # noqa: E402
from sokhan.models import User  # noqa: E402
from sqlalchemy import text  # noqa: E402


def _join_inline_job_threads(timeout_seconds: float = 15.0) -> None:
    """Let inline jobs started by this test finish before its DB goes away."""
    import threading
    import time

    deadline = time.monotonic() + timeout_seconds
    for thread in threading.enumerate():
        if thread.name.startswith("sokhan-job-") and thread.is_alive():
            thread.join(max(0.0, deadline - time.monotonic()))


@pytest.fixture()
def isolated_database_url(tmp_path):
    control = os.environ.get("SOKHAN_TEST_DATABASE_URL")
    if control is None:
        yield f"sqlite:///{tmp_path / 'test.sqlite3'}"
        return
    with temporary_database(control) as sandbox:
        yield sandbox.render_as_string(hide_password=False)


@pytest.fixture()
def app(tmp_path, monkeypatch, isolated_database_url):
    # Also point any CLI or settings-based connection at this test's DB.
    monkeypatch.setenv("DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CELERY_ENABLED", "false")
    monkeypatch.setenv("SUMMARY_ENABLED", "false")
    monkeypatch.setenv("FREE_MINUTES_PER_USER_PER_MONTH", "30")
    monkeypatch.setenv("PLAN_FREE_MAX_FILE_MINUTES", "10")
    monkeypatch.setenv("PLAN_PRO_MAX_FILE_MINUTES", "180")
    monkeypatch.setenv("PLAN_PRO_MONTHLY_MINUTES", "1200")

    from sokhan.api.routes_auth import reset_login_throttle
    from sokhan.config import get_settings

    get_settings.cache_clear()
    reset_login_throttle()
    db.reset()
    engine = db.configure(isolated_database_url)
    try:
        if engine.dialect.name == "postgresql":
            with engine.connect() as connection:
                if connection.scalar(text("SELECT current_database()")) != engine.url.database:
                    raise RuntimeError("refusing to migrate an unexpected database")
        db.create_all()
        yield create_app()
    finally:
        _join_inline_job_threads()
        engine.dispose()
        db.reset()
        get_settings.cache_clear()
        reset_login_throttle()


@pytest.fixture()
def app_factory(app, monkeypatch):
    """Build another app on the same test database with extra settings."""
    from sokhan.config import get_settings

    def _build(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        return create_app()

    return _build


@pytest.fixture()
def auth_headers_for():
    """Register a fresh account through the API and return bearer headers."""

    def _register(client, email="metrics@example.com"):
        body = client.post(
            "/auth/register", json={"email": email, "password": "parool-1234"}
        ).json()
        return {"Authorization": f"Bearer {body['api_token']}"}

    return _register


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def seeded_user(app):
    """A user created directly in the database (no HTTP roundtrip)."""
    token = generate_token()
    with db.session_scope() as session:
        user = User(
            email="sara@example.com",
            password_hash=hash_password("parool-1234"),
            token_hash=token_hash(token),
        )
        session.add(user)
        session.flush()
        user_id = user.id
    return {"token": token, "id": user_id}


@pytest.fixture()
def auth(seeded_user):
    return {"Authorization": f"Bearer {seeded_user['token']}"}


def make_wav_bytes(seconds=2.0, rate=16000):
    t = np.linspace(0, seconds, int(seconds * rate), endpoint=False)
    frames = (np.sin(2 * np.pi * 440.0 * t) * 32000).astype("<i2").tobytes()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)
    return buffer.getvalue()


@pytest.fixture()
def wav_bytes():
    return make_wav_bytes(2.0)


@pytest.fixture()
def wav_factory():
    """``wav_factory(seconds)`` -> WAV bytes of a 440 Hz tone."""
    return make_wav_bytes


@pytest.fixture()
def fake_engine(monkeypatch):
    """Swap the real Whisper engine for the deterministic test double."""
    from sokhan.core.transcribe import FakeTranscriber

    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: FakeTranscriber())


@pytest.fixture()
def wait_for_job():
    def _wait(client, headers, job_id, timeout_seconds=20):
        import time

        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            response = client.get(f"/jobs/{job_id}", headers=headers)
            if response.status_code == 200:
                body = response.json()
                if body["status"] in ("completed", "failed"):
                    return body
            time.sleep(0.2)
        raise AssertionError("job did not finish in time")

    return _wait
