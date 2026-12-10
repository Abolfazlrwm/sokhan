"""Schema management: bring any database to the current Alembic head.

The API calls :func:`upgrade_database` at startup, so a fresh install, an
upgrade from an older release and a database created by the pre-1.6
``create_all()`` bootstrap all end up on the same, versioned schema:

* **empty database** — every migration runs from ``0001`` and the result is
  stamped, so later releases can migrate it;
* **versioned database** (``alembic_version`` present) — pending migrations
  run, nothing else changes;
* **legacy database** (tables but no ``alembic_version``, i.e. created by
  ``Base.metadata.create_all()`` in releases up to 1.5) — the schema is
  matched against the additive revision history, stamped at the newest
  revision it already satisfies, then upgraded. Existing rows are never
  touched; only missing columns are added.

On Postgres the whole run holds a session-level advisory lock, so several
API replicas starting at once cannot race each other through the DDL.

Set ``AUTO_MIGRATE=false`` to manage the schema yourself with
``alembic -c alembic.ini upgrade head``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# Arbitrary, stable 64-bit key for pg_advisory_lock ("sokhan" in ASCII).
_PG_LOCK_KEY = 0x736F6B68616E

# Additive revision history used to date legacy (unversioned) databases:
# each revision is recognised by the column it introduced. Order matters —
# a database is stamped at the last revision of the longest satisfied prefix.
_LEGACY_MARKERS: tuple[tuple[str, tuple[str, str] | None], ...] = (
    ("0001", None),
    ("0002", ("segments", "confidence")),
    ("0003", ("jobs", "callback_url")),
    ("0004", ("users", "plan")),
    ("0005", ("jobs", "heartbeat_at")),
    # 0006 only recomputes derived search keys; it has no schema marker.
    ("0007", ("jobs", "audio_deleted_at")),
    ("0008", ("jobs", "transcript_revision")),
    ("0009", ("jobs", "published_at")),
    ("0010", ("users", "email_verified_at")),
)
_CORE_TABLES = frozenset({"users", "jobs", "segments", "usage_records"})


class SchemaError(RuntimeError):
    """The database holds tables Sokhan cannot safely adopt."""


def alembic_config(connection: Connection | None = None) -> Config:
    """Alembic config pointing at the packaged migrations.

    With a connection, migrations run on it (inside the caller's
    transaction) and the logging configuration is left alone.
    """
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    if connection is not None:
        config.attributes["connection"] = connection
        config.attributes["configure_logger"] = False
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    if head is None:  # pragma: no cover - the package always ships revisions
        raise SchemaError("no migrations found")
    return head


def current_revision(connection: Connection) -> str | None:
    if "alembic_version" not in inspect(connection).get_table_names():
        return None
    return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def detect_legacy_revision(connection: Connection) -> str:
    """Date an unversioned schema created by ``create_all()``.

    Raises SchemaError when the core tables are incomplete — that is not a
    Sokhan database we created, and guessing would risk the data in it.
    """
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    missing = _CORE_TABLES - tables
    if missing:
        raise SchemaError(
            "database has Sokhan tables but no alembic_version and is missing "
            f"{sorted(missing)}; refusing to guess its schema"
        )
    columns = {table: {c["name"] for c in inspector.get_columns(table)} for table in _CORE_TABLES}
    revision = _LEGACY_MARKERS[0][0]
    for candidate, marker in _LEGACY_MARKERS[1:]:
        if marker is None:  # pragma: no cover - only the base has no marker
            continue
        table, column = marker
        if column not in columns[table]:
            break
        revision = candidate
    return revision


@contextmanager
def _migration_lock(connection: Connection) -> Iterator[None]:
    if connection.dialect.name != "postgresql":
        yield
        return
    connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": _PG_LOCK_KEY})
    try:
        yield
    finally:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _PG_LOCK_KEY})


def upgrade_database(engine: Engine) -> str:
    """Migrate the database behind ``engine`` to head; returns the revision."""
    with engine.connect() as connection:
        with _migration_lock(connection):
            # The lock is session-level; commit after each step so the DDL
            # is durable before the lock is released.
            revision = current_revision(connection)
            tables = set(inspect(connection).get_table_names())
            if revision is None and tables & _CORE_TABLES:
                revision = detect_legacy_revision(connection)
                logger.warning(
                    "unversioned database found (created by create_all); "
                    "stamping it at revision %s before upgrading",
                    revision,
                )
                command.stamp(alembic_config(connection), revision)
                connection.commit()
            command.upgrade(alembic_config(connection), "head")
            connection.commit()
            final = current_revision(connection) or ""
    if engine.dialect.name == "postgresql":
        from sokhan.search import ensure_postgres_search_objects

        ensure_postgres_search_objects(engine)
    return final
