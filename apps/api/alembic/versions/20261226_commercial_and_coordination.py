"""Retention, contract commitments, transmittals and model issues

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

TABLES = ["model_issues", "retention_releases", "transmittal_items", "transmittals"]


def upgrade() -> None:
    op.create_table('transmittals',
    sa.Column('number', sa.String(length=40), nullable=True),
    sa.Column('subject', sa.String(length=200), nullable=False),
    sa.Column('recipient', sa.String(length=200), nullable=False),
    sa.Column('supplier_id', sa.Uuid(), nullable=True),
    sa.Column('purpose', sa.String(length=40), nullable=False),
    sa.Column('reply_due', sa.Date(), nullable=True),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('acknowledged_by', sa.String(length=200), nullable=True),
    sa.Column('acknowledged_on', sa.Date(), nullable=True),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('created_by_id', sa.Uuid(), nullable=True),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("purpose in ('construction', 'approval', 'information', 'tender', 'as_built')", name=op.f('ck_transmittals_purpose_choice')),
    sa.CheckConstraint("status in ('draft', 'sent', 'acknowledged', 'void')", name=op.f('ck_transmittals_status_choice')),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_transmittals_created_by_id')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['projects.organization_id', 'projects.id'], name=op.f('fk_transmittals_organization_id_project_id')),
    sa.ForeignKeyConstraint(['organization_id', 'supplier_id'], ['suppliers.organization_id', 'suppliers.id'], name=op.f('fk_transmittals_organization_id_supplier_id')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_transmittals_organization_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_transmittals')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_transmittals_organization_id_id'))
    )
    op.create_index(op.f('ix_transmittals_organization_id'), 'transmittals', ['organization_id'], unique=False)
    op.create_index(op.f('ix_transmittals_project_id'), 'transmittals', ['project_id'], unique=False)
    op.create_index(op.f('ix_transmittals_status'), 'transmittals', ['status'], unique=False)
    op.create_index(op.f('ix_transmittals_supplier_id'), 'transmittals', ['supplier_id'], unique=False)
    op.create_table('model_issues',
    sa.Column('number', sa.String(length=40), nullable=True),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('priority', sa.String(length=40), nullable=False),
    sa.Column('assignee_id', sa.Uuid(), nullable=True),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('document_id', sa.Uuid(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('guid', sa.String(length=36), nullable=True),
    sa.Column('bcf', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('created_by_id', sa.Uuid(), nullable=True),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind in ('clash', 'issue', 'request', 'remark')", name=op.f('ck_model_issues_kind_choice')),
    sa.CheckConstraint("priority in ('low', 'normal', 'high', 'critical')", name=op.f('ck_model_issues_priority_choice')),
    sa.CheckConstraint("status in ('open', 'in_progress', 'resolved', 'closed')", name=op.f('ck_model_issues_status_choice')),
    sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], name=op.f('fk_model_issues_assignee_id')),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_model_issues_created_by_id')),
    sa.ForeignKeyConstraint(['organization_id', 'document_id'], ['documents.organization_id', 'documents.id'], name=op.f('fk_model_issues_organization_id_document_id')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['projects.organization_id', 'projects.id'], name=op.f('fk_model_issues_organization_id_project_id')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_model_issues_organization_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_model_issues'))
    )
    op.create_index(op.f('ix_model_issues_assignee_id'), 'model_issues', ['assignee_id'], unique=False)
    op.create_index(op.f('ix_model_issues_document_id'), 'model_issues', ['document_id'], unique=False)
    op.create_index(op.f('ix_model_issues_organization_id'), 'model_issues', ['organization_id'], unique=False)
    op.create_index(op.f('ix_model_issues_project_id'), 'model_issues', ['project_id'], unique=False)
    op.create_index(op.f('ix_model_issues_status'), 'model_issues', ['status'], unique=False)
    op.create_index('uq_model_issues_guid', 'model_issues', ['project_id', 'guid'], unique=True, postgresql_where=sa.text('deleted_at is null'))
    op.create_table('retention_releases',
    sa.Column('number', sa.String(length=40), nullable=True),
    sa.Column('invoice_id', sa.Uuid(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=20, scale=4), nullable=False),
    sa.Column('reason', sa.String(length=300), nullable=False),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decided_by_id', sa.Uuid(), nullable=True),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('created_by_id', sa.Uuid(), nullable=True),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status in ('draft', 'submitted', 'approved', 'rejected', 'void')", name=op.f('ck_retention_releases_status_choice')),
    sa.CheckConstraint('amount >= 0', name=op.f('ck_retention_releases_amount_min')),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_retention_releases_created_by_id')),
    sa.ForeignKeyConstraint(['decided_by_id'], ['users.id'], name=op.f('fk_retention_releases_decided_by_id')),
    sa.ForeignKeyConstraint(['organization_id', 'invoice_id'], ['invoices.organization_id', 'invoices.id'], name=op.f('fk_retention_releases_organization_id_invoice_id')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['projects.organization_id', 'projects.id'], name=op.f('fk_retention_releases_organization_id_project_id')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_retention_releases_organization_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_retention_releases'))
    )
    op.create_index(op.f('ix_retention_releases_decided_by_id'), 'retention_releases', ['decided_by_id'], unique=False)
    op.create_index(op.f('ix_retention_releases_invoice_id'), 'retention_releases', ['invoice_id'], unique=False)
    op.create_index(op.f('ix_retention_releases_organization_id'), 'retention_releases', ['organization_id'], unique=False)
    op.create_index(op.f('ix_retention_releases_project_id'), 'retention_releases', ['project_id'], unique=False)
    op.create_index(op.f('ix_retention_releases_status'), 'retention_releases', ['status'], unique=False)
    op.create_table('transmittal_items',
    sa.Column('transmittal_id', sa.Uuid(), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('copies', sa.Integer(), nullable=False),
    sa.Column('revision_id', sa.Uuid(), nullable=True),
    sa.Column('revision_label', sa.String(length=20), nullable=True),
    sa.Column('sha256', sa.String(length=64), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('copies <= 100', name=op.f('ck_transmittal_items_copies_max')),
    sa.CheckConstraint('copies >= 1', name=op.f('ck_transmittal_items_copies_min')),
    sa.ForeignKeyConstraint(['organization_id', 'document_id'], ['documents.organization_id', 'documents.id'], name=op.f('fk_transmittal_items_organization_id_document_id')),
    sa.ForeignKeyConstraint(['organization_id', 'revision_id'], ['document_revisions.organization_id', 'document_revisions.id'], name=op.f('fk_transmittal_items_organization_id_revision_id')),
    sa.ForeignKeyConstraint(['organization_id', 'transmittal_id'], ['transmittals.organization_id', 'transmittals.id'], name=op.f('fk_transmittal_items_organization_id_transmittal_id')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_transmittal_items_organization_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_transmittal_items'))
    )
    op.create_index(op.f('ix_transmittal_items_document_id'), 'transmittal_items', ['document_id'], unique=False)
    op.create_index(op.f('ix_transmittal_items_organization_id'), 'transmittal_items', ['organization_id'], unique=False)
    op.create_index(op.f('ix_transmittal_items_revision_id'), 'transmittal_items', ['revision_id'], unique=False)
    op.create_index(op.f('ix_transmittal_items_transmittal_id'), 'transmittal_items', ['transmittal_id'], unique=False)
    op.add_column('contracts', sa.Column('budget_line_id', sa.Uuid(), nullable=True))
    op.create_index(op.f('ix_contracts_budget_line_id'), 'contracts', ['budget_line_id'], unique=False)
    op.create_foreign_key(op.f('fk_contracts_organization_id_budget_line_id'), 'contracts', 'budget_lines', ['organization_id', 'budget_line_id'], ['organization_id', 'id'])
    op.add_column('invoices', sa.Column('retention_percent', sa.Numeric(precision=9, scale=4), nullable=True))
    op.add_column('invoices', sa.Column('retention_amount', sa.Numeric(precision=20, scale=4), nullable=False, server_default='0'))
    op.add_column('invoices', sa.Column('retention_released', sa.Numeric(precision=20, scale=4), nullable=False, server_default='0'))
    op.add_column("organizations", sa.Column("external_ai", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column("organizations", "external_ai", server_default=None)
    # Invoices recorded before this release keep a retention of zero: what is payable on them must not change.
    for column in ("retention_amount", "retention_released"):
        op.alter_column("invoices", column, server_default=None)
    for name, rule in {"retention_percent_min": "retention_percent >= 0", "retention_percent_max":
                       "retention_percent <= 100", "retention_amount_min": "retention_amount >= 0",
                       "retention_released_min": "retention_released >= 0"}.items():
        op.create_check_constraint(op.f(f"ck_invoices_{name}"), "invoices", rule)
    for table in TABLES:
        op.execute(f"alter table {table} enable row level security")
        op.execute(f"alter table {table} force row level security")
        op.execute(f"""
            create policy tenant_isolation on {table}
            using (organization_id = nullif(current_setting('app.org_id', true), '')::uuid
                   or current_setting('app.system', true) = 'on')
            with check (organization_id = nullif(current_setting('app.org_id', true), '')::uuid
                        or current_setting('app.system', true) = 'on')""")


def downgrade() -> None:
    op.drop_column("organizations", "external_ai")
    op.drop_column('invoices', 'retention_released')
    op.drop_column('invoices', 'retention_amount')
    op.drop_column('invoices', 'retention_percent')
    op.drop_constraint(op.f('fk_contracts_organization_id_budget_line_id'), 'contracts', type_='foreignkey')
    op.drop_index(op.f('ix_contracts_budget_line_id'), table_name='contracts')
    op.drop_column('contracts', 'budget_line_id')
    op.drop_index(op.f('ix_transmittal_items_transmittal_id'), table_name='transmittal_items')
    op.drop_index(op.f('ix_transmittal_items_revision_id'), table_name='transmittal_items')
    op.drop_index(op.f('ix_transmittal_items_organization_id'), table_name='transmittal_items')
    op.drop_index(op.f('ix_transmittal_items_document_id'), table_name='transmittal_items')
    op.drop_table('transmittal_items')
    op.drop_index(op.f('ix_retention_releases_status'), table_name='retention_releases')
    op.drop_index(op.f('ix_retention_releases_project_id'), table_name='retention_releases')
    op.drop_index(op.f('ix_retention_releases_organization_id'), table_name='retention_releases')
    op.drop_index(op.f('ix_retention_releases_invoice_id'), table_name='retention_releases')
    op.drop_index(op.f('ix_retention_releases_decided_by_id'), table_name='retention_releases')
    op.drop_table('retention_releases')
    op.drop_index('uq_model_issues_guid', table_name='model_issues', postgresql_where=sa.text('deleted_at is null'))
    op.drop_index(op.f('ix_model_issues_status'), table_name='model_issues')
    op.drop_index(op.f('ix_model_issues_project_id'), table_name='model_issues')
    op.drop_index(op.f('ix_model_issues_organization_id'), table_name='model_issues')
    op.drop_index(op.f('ix_model_issues_document_id'), table_name='model_issues')
    op.drop_index(op.f('ix_model_issues_assignee_id'), table_name='model_issues')
    op.drop_table('model_issues')
    op.drop_index(op.f('ix_transmittals_supplier_id'), table_name='transmittals')
    op.drop_index(op.f('ix_transmittals_status'), table_name='transmittals')
    op.drop_index(op.f('ix_transmittals_project_id'), table_name='transmittals')
    op.drop_index(op.f('ix_transmittals_organization_id'), table_name='transmittals')
    op.drop_table('transmittals')
