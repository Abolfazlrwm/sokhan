"""email verification: when the account owner confirmed their address

Revision ID: 0010
Revises: 0009

``users.email_verified_at`` is set by an email-verification link or by a
password reset (which also proves the owner reads that inbox). Nullable:
accounts from before this revision are simply unverified, which only
matters where REQUIRE_VERIFIED_EMAIL=true.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    # Code before 0010 never reads the column; dropping it loses only the
    # verification timestamps.
    with op.batch_alter_table("users") as batch:
        batch.drop_column("email_verified_at")
