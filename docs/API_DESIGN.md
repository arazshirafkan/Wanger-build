# API design

Base path `/api/v1`. Interactive reference: `/api/v1/docs`. Machine-readable: `/api/v1/openapi.json`.

## Registers

Organization registers are at `/orgs/{org}/{resource}` and project registers at
`/orgs/{org}/projects/{project}/{resource}`.

| Request | Meaning |
|---|---|
| `GET /{resource}` | Page of records: `items`, `total`, `page`, `page_size`, and `refs`, the labels of referenced records |
| `POST /{resource}` | Create |
| `GET /{resource}/{id}` | Record, its lines, and the actions this user may take now |
| `PATCH /{resource}/{id}` | Change; must include the `version` that was read |
| `DELETE /{resource}/{id}` | Remove, unless other records refer to it |
| `POST /{resource}/{id}/actions/{action}` | Move through the workflow, for example `submit` or `approve` |
| `GET /{resource}/export?format=csv\|xlsx\|pdf` | Everything that matches the filters |

Query: `q`, `page`, `page_size` (at most 200), `sort=-due_date`, and filters such as `status=open,answered`,
`due_date__lte=2026-12-31` or `assignee_id=null`. An unknown filter is an error, not ignored.

## Conventions

- Decimals are strings: `"1250.50"`. Dates are `YYYY-MM-DD`; times are UTC.
- Errors: `{"error": {"code", "message", "details", "request_id"}}`. Rely on `code`, not on the message.
- `401` sign in, `403` not allowed, `404` absent or not visible to you, `409` changed by someone else or wrong state,
  `422` invalid, `429` too many requests, `503` busy or not available. After `429` and `503`, wait as `Retry-After` says.

## Authentication

Browsers use an HttpOnly cookie; writes also need an `X-Wanger-Client` header. Programs use
`Authorization: Bearer wb_…`. A token belongs to one organization, can be read-only and can expire. It acts with the
rights of the person who made it and cannot manage members or other tokens.

## Webhooks

Deliveries carry `Wanger-Event`, `Wanger-Delivery`, `Wanger-Timestamp` and `Wanger-Signature`. The signature is
`v1=` and the hexadecimal HMAC-SHA256 of `timestamp + "." + body` with the secret shown once at creation. Reject old
timestamps and use the delivery id to ignore repeats. A failed delivery is tried again with growing pauses, then marked
failed; the log is on the integrations page.

## Stability

Within `v1`, fields may be added but not removed or given another meaning.
