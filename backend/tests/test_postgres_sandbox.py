"""Test DB isolation: refuse unsafe targets and leave the control DB intact."""

import os
from uuid import uuid4

import psycopg
import pytest
from postgres_sandbox import control_url, temporary_database
from sqlalchemy import create_engine, text


@pytest.mark.parametrize(
    "value",
    [
        "",
        "sqlite:///sokhan_test",
        "postgresql+psycopg://localhost/sokhan",
        "postgresql+psycopg:///sokhan_test",
        "postgresql+psycopg://localhost/sokhan_test?dbname=other",
    ],
)
def test_invalid_control_urls_fail_before_connecting(value, monkeypatch):
    monkeypatch.setattr(psycopg, "connect", lambda **kwargs: pytest.fail("unexpected connection"))
    with pytest.raises(ValueError, match="control database"), temporary_database(value):
        pytest.fail("no sandbox should have been allocated")


def test_control_url_preserves_explicit_tls_mode():
    url = control_url("postgresql://localhost/sokhan_test?sslmode=verify-full")
    assert url.database == "sokhan_test"
    assert url.drivername == "postgresql+psycopg"
    assert url.query["sslmode"] == "verify-full"


@pytest.fixture()
def control_dsn():
    value = os.environ.get("SOKHAN_TEST_DATABASE_URL")
    if value is None:
        pytest.skip("requires the Postgres test service")
    return value


def test_cleanup_preserves_control_session_and_schema_even_after_test_failure(control_dsn):
    control = create_engine(control_url(control_dsn))
    identity = text(
        "SELECT pg_backend_pid(), current_database(), "
        "(SELECT oid FROM pg_namespace WHERE nspname = 'public')"
    )
    try:
        with control.connect() as observer:
            before = observer.execute(identity).one()
            with pytest.raises(RuntimeError, match="simulated test failure"):
                with temporary_database(control_dsn) as sandbox:
                    name = sandbox.database
                    assert name != before[1]
                    isolated = create_engine(sandbox)
                    try:
                        with isolated.begin() as conn:
                            assert conn.scalar(text("SELECT current_database()")) == name
                            conn.execute(text("CREATE TABLE sandbox_only (id integer)"))
                    finally:
                        isolated.dispose()
                    raise RuntimeError("simulated test failure")
            assert observer.execute(identity).one() == before
            assert not observer.scalar(
                text("SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname = :name)"),
                {"name": name},
            )
    finally:
        control.dispose()


def test_name_collision_never_adopts_or_deletes_existing_database(control_dsn, monkeypatch):
    # The first context owns this throwaway DB. The second cannot adopt it
    # even if the generated names collide, and must not run any cleanup.
    collision = uuid4()
    monkeypatch.setattr("postgres_sandbox.uuid4", lambda: collision)
    with temporary_database(control_dsn) as first:
        with pytest.raises(psycopg.errors.DuplicateDatabase), temporary_database(control_dsn):
            pytest.fail("the second CREATE must fail")
        survivor = create_engine(first)
        try:
            with survivor.connect() as connection:
                assert connection.scalar(text("SELECT current_database()")) == first.database
        finally:
            survivor.dispose()
