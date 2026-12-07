"""Disposable PostgreSQL databases for tests. Never reset the database in the URL."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def control_url(value: str) -> URL:
    """Require an explicit test control DB and reject DSN target overrides."""
    try:
        url = make_url(value)
        valid = (
            url.drivername in {"postgresql", "postgresql+psycopg"}
            and url.host
            and url.database == "sokhan_test"
            and set(url.query) <= {"sslmode"}
            and isinstance(url.query.get("sslmode", "prefer"), str)
        )
    except (ArgumentError, ValueError):
        valid = False
    if not valid:
        # Do not include the URL (or a parsing exception containing the password).
        raise ValueError(
            "SOKHAN_TEST_DATABASE_URL must name the PostgreSQL control database "
            "sokhan_test on an explicit host; only sslmode is accepted as a query option"
        )
    return url.set(drivername="postgresql+psycopg")


@contextmanager
def temporary_database(value: str) -> Iterator[URL]:
    control = control_url(value)
    name = f"sokhan_pytest_{uuid4().hex}"
    # Ask libpq to connect to the DB in the URL, not one named in PGDATABASE.
    with psycopg.connect(
        dbname=control.database,
        host=control.host,
        port=control.port or 5432,
        user=control.username,
        password=control.password,
        **dict(control.query),
        autocommit=True,
    ) as connection:
        if connection.info.dbname != control.database:
            raise RuntimeError("PostgreSQL connected to an unexpected control database")
        # template0 is a clean template, even on a server with a customised template1.
        # No IF NOT EXISTS: collision or missing CREATEDB privilege must stop here.
        connection.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name))
        )
        try:
            yield control.set(database=name)
        finally:
            # Reached only after our CREATE succeeded. Never disconnect other
            # clients; if our own connections leak, fail rather than FORCE-drop.
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
