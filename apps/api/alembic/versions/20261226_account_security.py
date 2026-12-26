"""Two-step verification, security events, and row-level security on the identity tables

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

ORG = "organization_id = nullif(current_setting('app.org_id', true), '')::uuid"
SYSTEM = "current_setting('app.system', true) = 'on'"
MINE = "user_id = nullif(current_setting('app.user_id', true), '')::uuid"
MY_ORGS = f"in (select organization_id from memberships where {MINE})"  # noqa: S608 - constants only
TOKEN = "token_hash = nullif(current_setting('app.token_hash', true), '')"  # noqa: S105 - a condition
# What may be read before an organization is chosen, on top of the chosen organization's own rows.
READ = {"memberships": MINE, "roles": f"organization_id {MY_ORGS}", "role_permissions": None, "invitations": TOKEN,
        "api_tokens": TOKEN}


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret", sa.String(300)))
    op.add_column("users", sa.Column("totp_enabled_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("totp_last_step", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("users", "totp_last_step", server_default=None)
    op.add_column("users", sa.Column("recovery_codes", postgresql.ARRAY(sa.String(64)), nullable=False,
                                     server_default="{}"))
    op.add_column("organizations", sa.Column("require_mfa", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column("organizations", "require_mfa", server_default=None)
    op.create_table(
        "security_events",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("ip", sa.String(64)),
        sa.Column("user_agent", sa.String(300)),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False))
    op.create_index("ix_security_events_recent", "security_events", ["user_id", "created_at"])
    op.execute("create trigger append_only before update on security_events "
               "for each row execute function wanger_append_only()")

    for table, extra in READ.items():
        op.execute(f"alter table {table} enable row level security")
        op.execute(f"alter table {table} force row level security")
        using = f"{ORG} or {SYSTEM}" + (f" or {extra}" if extra else "")
        op.execute(f"create policy tenant_isolation on {table} using ({using}) with check ({ORG} or {SYSTEM})")
    own = ORG.replace("organization_id", "id", 1)
    op.execute("alter table organizations enable row level security")
    op.execute("alter table organizations force row level security")
    op.execute(f"create policy tenant_isolation on organizations using ({own} or {SYSTEM} or id {MY_ORGS}) "
               f"with check ({own} or {SYSTEM})")


def downgrade() -> None:
    for table in (*READ, "organizations"):
        op.execute(f"drop policy tenant_isolation on {table}")
        op.execute(f"alter table {table} no force row level security")
        op.execute(f"alter table {table} disable row level security")
    op.drop_table("security_events")
    op.drop_column("organizations", "require_mfa")
    for column in ("recovery_codes", "totp_last_step", "totp_enabled_at", "totp_secret"):
        op.drop_column("users", column)
