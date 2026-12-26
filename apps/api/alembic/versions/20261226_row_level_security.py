"""Row-level security and append-only tables

Table names are listed literally: a migration must keep meaning the same thing when the models change later. New
tenant tables need their own policy; tests/test_migrations.py fails if one is missing.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = ["activities", "activity_dependencies", "ai_interactions", "assets", "assignments", "attachments", "audit_logs", "baseline_activities", "budget_lines", "budget_revision_lines", "budget_revisions", "budgets", "calculation_templates", "catalog_items", "certifications", "change_order_lines", "change_orders", "checklist_template_items", "checklist_templates", "claims", "comments", "contract_obligations", "contract_parties", "contracts", "corrective_actions", "correspondence", "daily_reports", "defects", "deliveries", "document_revisions", "documents", "equipment", "equipment_usage", "estimate_lines", "estimates", "exchange_rates", "expenses", "goods_receipt_lines", "goods_receipts", "handover_items", "hazards", "holidays", "incidents", "inspection_items", "inspections", "invoice_lines", "invoices", "ledger_entries", "material_consumption", "materials", "measurements", "non_conformances", "notifications", "number_sequences", "payments", "people", "progress_reports", "project_memberships", "project_phases", "project_risks", "projects", "purchase_order_lines", "purchase_orders", "purchase_request_lines", "purchase_requests", "quotation_lines", "quotations", "record_links", "rfi_responses", "rfis", "rfq_lines", "rfq_suppliers", "rfqs", "risk_assessments", "schedule_baselines", "site_observations", "stakeholders", "submittals", "suppliers", "sync_operations", "tasks", "tax_rates", "timesheets", "webhook_deliveries", "webhooks", "work_items", "workforce_entries"]
APPEND_ONLY = ("audit_logs", "ledger_entries")


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"alter table {table} enable row level security")
        # FORCE makes the policy apply to the table owner, which is the role the application connects as.
        op.execute(f"alter table {table} force row level security")
        op.execute(f"""
            create policy tenant_isolation on {table}
            using (organization_id = nullif(current_setting('app.org_id', true), '')::uuid
                   or current_setting('app.system', true) = 'on')
            with check (organization_id = nullif(current_setting('app.org_id', true), '')::uuid
                        or current_setting('app.system', true) = 'on')""")
    op.execute("""
        create function wanger_append_only() returns trigger language plpgsql as $$
        begin
            raise exception '% is append-only', tg_table_name using errcode = 'restrict_violation';
        end $$""")
    for table in APPEND_ONLY:
        op.execute(f"create trigger append_only before update or delete on {table} "
                   "for each row execute function wanger_append_only()")
        op.execute(f"create trigger append_only_truncate before truncate on {table} "
                   "for each statement execute function wanger_append_only()")


def downgrade() -> None:
    for table in APPEND_ONLY:
        op.execute(f"drop trigger append_only on {table}")
        op.execute(f"drop trigger append_only_truncate on {table}")
    op.execute("drop function wanger_append_only()")
    for table in TABLES:
        op.execute(f"drop policy tenant_isolation on {table}")
        op.execute(f"alter table {table} no force row level security")
        op.execute(f"alter table {table} disable row level security")
