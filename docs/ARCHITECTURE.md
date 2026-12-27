# Architecture

```mermaid
flowchart LR
  B[Browser app<br/>React, IndexedDB queue] -->|same origin /api| N[nginx]
  N --> A[API<br/>FastAPI]
  A --> P[(PostgreSQL)]
  A --> R[(Redis: rate counters)]
  A --> F[(Private files<br/>disk or S3)]
  W[Worker] --> P
  W -->|signed webhooks| X[Customer systems]
  W -->|SMTP| M[E-mail]
  A -.optional.-> L[Language model]
```

One modular monolith, one database and one worker. [ADR 1](adr/0001-modular-monolith.md) explains why.

## Backend (`apps/api/wanger`)

| Folder | Responsibility |
|---|---|
| `core` | Configuration, tenant session, permissions, money, units, formulas, storage, and the resource engine |
| `models` | SQLAlchemy tables; columns carry the labels, kinds and limits that forms and exports use |
| `services` | Business rules: scheduling, cost, estimating, intelligence, graph, AI, sync, exports, outbound messages |
| `api` | HTTP routes; thin |

**The resource engine** (`core/resource.py`) is the centre. Each of the 61 registers is a declaration: a model, a permission
area, its lines, and its state transitions. Reading, filtering, validation, tenant checks, optimistic locking, history,
notifications and webhooks then have a single implementation. Rules that differ are hooks (`before_save`, `after_save`,
transition effects) in `services`. See [ADR 2](adr/0002-resource-engine.md).

## Frontend (`apps/web/src`)

| Folder | Responsibility |
|---|---|
| `lib` | API client, session, number and date formatting, offline queue, translations |
| `components` | Interface parts, and the generic form, record and table views built from the API's metadata |
| `pages` | Screens. Registers share one page; schedule, cost, site, insights and similar have their own |

The API describes its registers at `/orgs/{id}/meta`. A new field appears in forms, tables, filters and exports without
frontend work; it needs a translation, which a test enforces.

## Path of a write

1. The session or token is checked, then the browser-request header and origin.
2. The organization is set on the database transaction, which activates row-level security.
3. The membership, role and project access are loaded; the action is authorized.
4. The payload is validated, references are checked to be in the same project, and `version` is compared.
5. The record, its history, notifications and queued webhooks are committed together.

## Scaling

The API holds no state, so more copies can run. The worker claims rows with `SKIP LOCKED`, so more than one is safe. The
first limit is processor time in the API, then PostgreSQL's connections. Each process admits only as many requests as it has
database connections and lets the others wait; after 15 seconds a request is answered with `503` and `Retry-After`. See
[ADR 9](adr/0009-admission-before-threads.md). Without Redis, rate limits are counted per process.

## Failures

| What fails | What happens |
|---|---|
| Database | `/ready` and requests answer `503`; nothing is half written, because each request is one transaction |
| Redis | Rate limits are counted per process |
| Worker | Nothing is lost: mail and webhooks wait in the database, and an alert fires after 30 minutes |
| Mail server, webhook receiver | Eight attempts over about four and a half days, then marked failed |
| Virus scanner, if configured | Uploads are refused |
| Language model | The user sees an error; no other feature uses it |

## Tracing a problem

Each request has an id: in the response header, in error messages and in every log line. There is no distributed tracing.
