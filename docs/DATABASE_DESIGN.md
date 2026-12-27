# Database design

PostgreSQL, 103 tables including Alembic's own. 97 have forced row-level security; the other six are `users`,
`auth_tokens`, `user_sessions`, `security_events`, `outbound_emails` and `alembic_version`. Five migrations.

| Base | Adds | Used by |
|---|---|---|
| `Entity` | UUID key, creation time | Sessions, tokens, outgoing mail |
| `OrgRow` | `organization_id` | Ledger, audit log, notifications |
| `OrgRecord` | author, update time, `version`, soft delete | Suppliers, people, rates |
| `ProjectRecord` | `project_id` | Almost everything else |
| `Line` | parent and position | Order lines, crew entries, checklist answers |

**Rules**

- Tenant references are composite foreign keys that include `organization_id`, so a record cannot point into another
  organization even if application code is wrong.
- Row-level security is forced on every table that belongs to an organization. See [TENANT_ISOLATION.md](TENANT_ISOLATION.md).
- `ledger_entries` and `audit_logs` reject updates and deletes through a trigger; corrections are new rows.
- Money, quantities and rates are `numeric`. No floating point is stored.
- `version` increases with every change and is required for edits. A stale version returns `409`.
- Deleting marks `deleted_at`. Unique indexes ignore deleted rows. A record that others refer to cannot be deleted.
- Human-readable numbers (`PO-0001`) come from `number_sequences`, locked per project.
- Status columns are text with check constraints, which are easier to change than PostgreSQL enumerations.

**Migrations.** `uv run alembic upgrade head`. `tests/test_migrations.py` applies them to an empty database and compares
the result with the models, so a model change without a migration fails.
