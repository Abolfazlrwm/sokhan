"""preserve model text and protect transcript revisions during review

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs", sa.Column("transcript_revision", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("jobs", sa.Column("original_summary", sa.Text(), nullable=True))
    op.add_column("segments", sa.Column("original_text", sa.Text(), nullable=True))


def downgrade() -> None:
    # Dropping these columns would discard model originals for edited jobs.
    # Refuse instead of silently losing provenance during a rollback.
    bind = op.get_bind()
    for table, column in (("segments", "original_text"), ("jobs", "original_summary")):
        relation = sa.table(table, sa.column(column))
        if bind.scalar(
            sa.select(sa.literal(1))
            .select_from(relation)
            .where(relation.c[column].is_not(None))
            .limit(1)
        ):
            raise RuntimeError("Restore all corrected transcripts before downgrading from 0008")
    op.drop_column("segments", "original_text")
    op.drop_column("jobs", "original_summary")
    op.drop_column("jobs", "transcript_revision")
