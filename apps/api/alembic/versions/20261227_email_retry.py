"""When to try an e-mail again

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("outbound_emails", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False,
                                               server_default=sa.text("now()")))
    op.alter_column("outbound_emails", "next_attempt_at", server_default=None)
    op.create_index("ix_outbound_emails_due", "outbound_emails", ["status", "next_attempt_at"])


def downgrade() -> None:
    op.drop_index("ix_outbound_emails_due", "outbound_emails")
    op.drop_column("outbound_emails", "next_attempt_at")
