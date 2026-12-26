# Tenant isolation

An organization is a tenant. Four independent layers keep tenants apart.

1. **Membership.** The organization in the URL must match an active membership, or the answer is `404`.
2. **Queries.** The resource engine adds the organization, and for project records the project, to every query.
3. **Row-level security.** Each transaction sets `app.org_id`. PostgreSQL hides rows of other organizations and refuses
   to write them, even if a query forgot its filter. With nothing set, no rows are visible.
4. **Composite foreign keys.** A reference includes the organization, so records cannot be linked across tenants.

Tables that must be readable before an organization is known (`users`, `user_sessions`, `auth_tokens`, `organizations`,
`memberships`, `roles`, `role_permissions`, `invitations`, `api_tokens`, `outbound_emails`) have no row-level security.
For these, isolation depends on layers 1, 2 and 4.

## The database role matters

PostgreSQL does not apply row-level security to superusers or roles with `BYPASSRLS`. Connect with an ordinary role.
`infrastructure/postgres/init.sh` creates one. `/api/v1/ready` returns `503 unsafe_database_role` otherwise.

The worker sets `app.system` to serve all tenants. Nothing in the HTTP API does this.

For the same reason, a database dump taken with the application role is empty. Use
[the backup script](BACKUP_AND_RECOVERY.md).

## Within an organization

People see the projects they are members of, unless their role has `project.access_all`. A project they cannot see
answers `404`, including through search, the portfolio, the graph and the assistant.

## Evidence

`tests/test_isolation.py` calls every register as a member of another organization, tries cross-tenant references, and
queries the database directly without filters. `tests/test_migrations.py` fails if a tenant table lacks a policy.
