"""queue timestamps: when a job entered the queue and when it was last published

Revision ID: 0009
Revises: 0008

``queued_at`` is set when a job is created or retried and drives the
queue-age metric (``created_at`` overstated it for retried jobs).
``published_at`` is the last hand-off to the broker; the periodic orphan
sweep republishes a job at most once per ``JOB_STALE_SECONDS`` by
compare-and-set on it. Both are nullable: rows from before this revision
fall back to ``created_at``.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Operational timestamps only; the code before 0009 never reads them.
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("published_at")
        batch.drop_column("queued_at")
