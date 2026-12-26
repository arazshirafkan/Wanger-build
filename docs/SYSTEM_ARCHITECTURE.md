# System architecture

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

**The resource engine** (`core/resource.py`) is the centre. Each of the 58 registers is a declaration: a model, a permission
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
first limit will be PostgreSQL; list endpoints are paged and tenant columns are indexed. Without Redis, rate limits are
counted per process.
