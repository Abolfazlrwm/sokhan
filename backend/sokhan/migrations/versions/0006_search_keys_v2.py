"""recompute jobs.text_normalized with the v2 search normalization

Search keys now fold diacritics, digits, presentation forms and hamza
carriers (audit ASR-01). Stored keys are derived data: they are recomputed
from jobs.text in batches; no user-written column is touched. The
downgrade is a no-op on purpose - v1 keys are a subset of what v2 matches,
and recomputing them would need the old function.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06

"""

import sqlalchemy as sa
from alembic import op

from sokhan.core.persian import normalize_for_search

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_BATCH = 500


def upgrade() -> None:
    connection = op.get_bind()
    jobs = sa.table(
        "jobs",
        sa.column("id", sa.String),
        sa.column("text", sa.Text),
        sa.column("text_normalized", sa.Text),
    )
    last_id = ""
    while True:
        rows = connection.execute(
            sa.select(jobs.c.id, jobs.c.text)
            .where(jobs.c.id > last_id, jobs.c.text.is_not(None))
            .order_by(jobs.c.id)
            .limit(_BATCH)
        ).all()
        if not rows:
            break
        for job_id, text in rows:
            connection.execute(
                jobs.update()
                .where(jobs.c.id == job_id)
                .values(text_normalized=normalize_for_search(text))
            )
        last_id = rows[-1][0]


def downgrade() -> None:
    pass
