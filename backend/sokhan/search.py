"""Archive search over normalized transcript text.

Both Postgres and SQLite search the same `jobs.text_normalized` column that
the pipeline fills with `normalize_for_search(text)` — `normalize_persian`
plus punctuation stripping, so phrase queries keep matching the punctuated
text the restoration pass stores. Postgres additionally gets a pg_trgm GIN
index so substring queries stay fast on large archives; SQLite
(development, CI) falls back to plain ILIKE. See docs/adr/0001 and
docs/architecture.md.
"""

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from sokhan.core.persian import normalize_for_search
from sokhan.models import Job, job_list_options


def _like_pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_jobs(session: Session, user_id: str, query: str, limit: int = 50) -> list[Job]:
    """Return the user's jobs matching the query in text or filename.

    The rows are list rows: transcript columns are matched in SQL but not
    loaded (see ``job_list_options``).
    """
    normalized = normalize_for_search(query).strip()
    stmt = select(Job).options(*job_list_options()).where(Job.user_id == user_id)
    if normalized:
        like = _like_pattern(normalized)
        conditions: list[ColumnElement[bool]] = [
            Job.text_normalized.ilike(like, escape="\\"),
            Job.filename.ilike(like, escape="\\"),
        ]
        if session.get_bind().dialect.name == "postgresql":
            # Typo tolerance on Postgres: word similarity of the query against
            # the closest stretch of the transcript must reach
            # pg_trgm.word_similarity_threshold (0.6 by default). The former
            # `similarity(...) > 0` matched any transcript sharing a single
            # trigram with the query - i.e. nearly every Persian transcript.
            # `%>` is served by the GIN trigram index.
            conditions.append(Job.text_normalized.op("%>")(normalized))
        stmt = stmt.where(or_(*conditions))
    return list(session.scalars(stmt.order_by(Job.created_at.desc()).limit(limit)))


def ensure_postgres_search_objects(engine: Engine) -> None:
    """Create the pg_trgm extension and GIN index (idempotent)."""
    from sqlalchemy import text

    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_jobs_text_normalized_trgm "
                "ON jobs USING gin (text_normalized gin_trgm_ops)"
            )
        )
