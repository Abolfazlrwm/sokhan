"""Schema management regression tests (audit COR-01).

Before 1.6 the API bootstrapped tables with ``create_all()`` and never stamped
``alembic_version``: the documented ``alembic upgrade head`` then failed with
"table users already exists", and databases from older releases never got new
columns. These tests pin the fixed behaviour on SQLite; CI repeats the suite
on Postgres.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sokhan import models  # noqa: F401  (registers the tables)
from sokhan.db import Base
from sokhan.migrate import (
    MIGRATIONS_DIR,
    SchemaError,
    alembic_config,
    current_revision,
    detect_legacy_revision,
    head_revision,
    upgrade_database,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture()
def engine(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'schema.sqlite3'}")
    yield engine
    engine.dispose()


def _columns(engine, table):
    return {column["name"] for column in sa.inspect(engine).get_columns(table)}


def _revision(engine):
    with engine.connect() as connection:
        return current_revision(connection)


def test_fresh_database_is_migrated_and_stamped(engine):
    assert upgrade_database(engine) == head_revision()
    assert _revision(engine) == head_revision()


def test_migrations_match_the_models(engine):
    """Autogenerate finds nothing: migrations and ORM models agree."""
    upgrade_database(engine)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def test_upgrade_is_idempotent(engine):
    upgrade_database(engine)
    assert upgrade_database(engine) == head_revision()


def test_database_created_by_create_all_is_adopted(engine):
    """The exact state every <=1.5 compose install is in."""
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO users (id, email, password_hash, token_hash, plan, created_at) "
                "VALUES ('u1', 'a@example.com', 'x', 't1', 'pro', '2026-01-01')"
            )
        )
    with engine.connect() as connection:
        # Dated by the newest schema marker it carries.
        assert detect_legacy_revision(connection) == head_revision()
    assert upgrade_database(engine) == head_revision()
    with engine.connect() as connection:
        assert connection.execute(sa.text("SELECT plan FROM users")).scalar() == "pro"


def test_old_release_schema_gets_the_missing_columns(engine):
    """A create_all database from the 0002 era (no callback_url, no plan)."""
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0002")
        connection.execute(sa.text("DROP TABLE alembic_version"))
        connection.execute(
            sa.text(
                "INSERT INTO users (id, email, password_hash, token_hash, created_at) "
                "VALUES ('u1', 'old@example.com', 'x', 't1', '2026-01-01')"
            )
        )
    assert "plan" not in _columns(engine, "users")
    with engine.connect() as connection:
        assert detect_legacy_revision(connection) == "0002"

    upgrade_database(engine)

    assert {"plan", "plan_expires_at"} <= _columns(engine, "users")
    assert "callback_url" in _columns(engine, "jobs")
    with engine.connect() as connection:
        row = connection.execute(sa.text("SELECT email, plan FROM users")).one()
    assert tuple(row) == ("old@example.com", "free")


def test_foreign_partial_schema_is_refused(engine):
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)"))
    with pytest.raises(SchemaError):
        upgrade_database(engine)


def test_unrelated_tables_do_not_block_a_fresh_install(engine):
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE something_else (id INTEGER PRIMARY KEY)"))
    assert upgrade_database(engine) == head_revision()


def test_revision_template_ships_with_the_package():
    assert (MIGRATIONS_DIR / "script.py.mako").is_file()
    assert (MIGRATIONS_DIR / "env.py").is_file()


def test_alembic_cli_works_on_a_database_bootstrapped_by_the_api(tmp_path):
    """The README upgrade command must succeed after the API created the DB."""
    url = f"sqlite:///{(tmp_path / 'cli.sqlite3').as_posix()}"
    engine = sa.create_engine(url)
    upgrade_database(engine)
    engine.dispose()
    environment = dict(os.environ, DATABASE_URL=url)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr


def test_startup_refuses_outdated_schema_without_auto_migrate(tmp_path, monkeypatch):
    import sokhan.db as db
    from fastapi.testclient import TestClient
    from sokhan.config import get_settings
    from sokhan.main import create_app

    monkeypatch.setenv("AUTO_MIGRATE", "false")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    db.reset()
    db.configure(f"sqlite:///{tmp_path / 'stale.sqlite3'}")
    try:
        with pytest.raises(RuntimeError, match="alembic"):
            with TestClient(create_app()):
                pass
        db.create_all()
        with TestClient(create_app()) as client:
            assert client.get("/").status_code == 200
    finally:
        db.reset()
        get_settings.cache_clear()


def test_review_upgrade_preserves_existing_cues_and_summary(engine):
    # A real 1.8 database, with data, on a disposable file only.
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0007")
        connection.execute(
            sa.text(
                "INSERT INTO users (id,email,password_hash,token_hash,created_at) "
                "VALUES ('u','sample@example.com','x','t','2026-01-01')"
            )
        )
        connection.execute(
            sa.text(
                "INSERT INTO jobs (id,user_id,filename,stored_path,language,status,progress,"
                "duration_seconds,want_summary,text,summary,created_at) VALUES "
                "('j','u','a.wav','unused','fa','completed',100,4,1,'سلام','خلاصه','2026-01-01')"
            )
        )
        connection.execute(
            sa.text(
                'INSERT INTO segments (job_id,position,start,"end",text,confidence) '
                "VALUES ('j',0,0,4,'سلام',0.7)"
            )
        )
    upgrade_database(engine)
    with engine.begin() as connection:
        row = connection.execute(
            sa.text("SELECT text,summary,transcript_revision,original_summary FROM jobs")
        ).one()
        assert tuple(row) == ("سلام", "خلاصه", 0, None)
        assert tuple(
            connection.execute(sa.text("SELECT text,confidence,original_text FROM segments")).one()
        ) == ("سلام", 0.7, None)
        connection.execute(sa.text("UPDATE segments SET original_text=text, text='درود'"))
    with engine.begin() as connection:
        # Revisions after 0008 hold no review data and step down freely.
        command.downgrade(alembic_config(connection), "0008")
    with engine.begin() as connection:
        with pytest.raises(RuntimeError, match="Restore all corrected transcripts"):
            command.downgrade(alembic_config(connection), "0007")
    assert _revision(engine) == "0008"


def test_queue_timestamps_migration_round_trips_with_data(engine):
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0008")
        connection.execute(
            sa.text(
                "INSERT INTO users (id,email,password_hash,token_hash,created_at) "
                "VALUES ('u','sample@example.com','x','t','2026-01-01')"
            )
        )
        connection.execute(
            sa.text(
                "INSERT INTO jobs (id,user_id,filename,stored_path,language,status,progress,"
                "duration_seconds,want_summary,created_at) VALUES "
                "('j','u','a.wav','unused','fa','queued',0,4,0,'2026-01-01')"
            )
        )
    upgrade_database(engine)
    with engine.begin() as connection:
        # Pre-0009 rows carry no timestamps; readers fall back to created_at.
        assert tuple(
            connection.execute(sa.text("SELECT status,queued_at,published_at FROM jobs")).one()
        ) == ("queued", None, None)
        connection.execute(sa.text("UPDATE jobs SET published_at='2026-02-01'"))
    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0008")
    assert _revision(engine) == "0008"
    with engine.begin() as connection:
        assert connection.execute(sa.text("SELECT status FROM jobs")).scalar_one() == "queued"
    upgrade_database(engine)
    assert _revision(engine) == head_revision()
