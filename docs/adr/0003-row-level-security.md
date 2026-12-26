# 3. Row-level security in PostgreSQL

Status: accepted

**Situation.** A forgotten filter in one query would show a customer another customer's data.

**Decision.** Force row-level security on every business table, in addition to filters in the code and composite
foreign keys.

**Cost.** The database role must be ordinary, backups need the superuser, and every new table needs a policy. The
readiness check and a test guard the first and the last.
