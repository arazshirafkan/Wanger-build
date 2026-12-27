# Tenant isolation

An organization is a tenant. Four independent layers keep tenants apart.

1. **Membership.** The organization in the URL must match an active membership, or the answer is `404`.
2. **Queries.** The resource engine adds the organization, and for project records the project, to every query.
3. **Row-level security.** Each transaction sets `app.org_id`. PostgreSQL hides rows of other organizations and refuses
   to write them, even if a query forgot its filter. With nothing set, no rows are visible.
4. **Composite foreign keys.** A reference includes the organization, so records cannot be linked across tenants.

Organizations, memberships, roles, invitations and API tokens must be found before an organization is known. Their policies
open only the rows that belong to the signed-in person (`app.user_id`) or to the presented invitation or token
(`app.token_hash`).

Five tables belong to people or to the installation, not to an organization, and have no row-level security: `users`,
`user_sessions`, `auth_tokens`, `security_events` and `outbound_emails`. No endpoint lists them across people.

## The database role matters

PostgreSQL does not apply row-level security to superusers or roles with `BYPASSRLS`. Connect with an ordinary role.
`infrastructure/postgres/init.sh` creates one. `/api/v1/ready` returns `503 unsafe_database_role` otherwise.

The worker, the operator's command line and the metrics set `app.system` to serve all tenants. No request on behalf of a
user does. Someone who can run any SQL as the application role can set these values too: row-level security protects
against forgotten filters, not against a stolen database password.

For the same reason, a database dump taken with the application role is empty. Use
[the backup script](BACKUP_AND_RECOVERY.md).

## Within an organization

People see the projects they are members of, unless their role has `project.access_all`. A project they cannot see
answers `404`, including through search, the portfolio, the graph and the assistant. There are no permissions on single
documents: who may read documents in a project reads all of them.

## Evidence

`tests/test_isolation.py` goes through every project route in the API's own list as an outsider, tries cross-tenant
references, reuses pooled connections, and queries the database directly without filters. `tests/test_account_security.py`
does the same for the identity tables. `tests/test_migrations.py` fails if a tenant table lacks a policy. The recovery
check repeats the row test on restored data.
