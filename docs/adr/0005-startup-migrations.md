# ADR 0005: Versioned schema, migrated by the API at startup

- Status: accepted
- Date: 2026-12-07 (records the decision shipped in 1.6.0)

## Context

Releases up to 1.5 created tables with `Base.metadata.create_all()`. That
cannot add a column to an existing table, so every schema change after the
first install silently broke upgrades of self-hosted databases. Sokhan is
installed by people who run `docker compose up` and expect upgrades to just
work; most will never run a migration tool by hand.

## Decision

- Every schema change is an **Alembic revision** under
  `backend/sokhan/migrations/versions/`, reversible where the data allows.
- The API migrates to head **on startup** (`sokhan.migrate.upgrade_database`,
  `AUTO_MIGRATE=true` by default). Operators who manage schemas themselves
  set `AUTO_MIGRATE=false`; the API then refuses to start on an outdated
  schema instead of serving with missing columns.
- Pre-Alembic databases are **adopted, not guessed**: the schema is matched
  against the additive history (each revision is recognized by the column it
  introduced), stamped at the newest revision it satisfies, then upgraded.
  Rows are never rewritten; an incomplete set of core tables is refused.
- On PostgreSQL the whole run holds an advisory lock, so replicas starting
  together cannot race through the DDL.
- `/readyz` reports `outdated_schema` when the database is not at the head
  this release needs.

## Consequences

- Upgrading is "pull the new image and restart"; `test_migrations.py`
  covers a fresh install, adoption of a `create_all()` database, an old
  release's schema, refusal of a foreign partial schema, and the startup
  refusal with `AUTO_MIGRATE=false`.
- A downgrade that would lose data refuses instead (0008 keeps human
  corrections: it will not drop `segments.original_text` while any exist).
- Startup takes the migration time of new revisions; data migrations stay
  small or move to the CLI (`sokhan migrate`).
