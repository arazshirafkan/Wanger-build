# Release readiness

Assessed on 27 December 2026 by the people and tools that build this software. **It is not an independent audit, a
penetration test or a certification.**

## Recommendation: controlled pilot

One contractor, one real project, people who know that this is a pilot, daily encrypted backups, and the existing tools kept
running beside it. **Not** for wider use, and not as the only record of money or safety.

## Evidence

| Question | Evidence | Repeat with |
|---|---|---|
| Does the business logic work? | 245 API tests on real PostgreSQL, 93 % of lines, including a 16-step workflow from estimate to handover | `uv run pytest --cov=wanger` |
| Do people get through it? | 53 browser tests on desktop, tablet and phone sizes, English and Persian, against the containers | `npm run e2e` |
| Are customers separated? | Every project route tried as an outsider; forced row-level security on 97 tables; direct database queries | `tests/test_isolation.py` |
| Does each insight rule do what it says? | 22 rules, each with a case where it fires and one where it must not | `tests/test_rules.py` |
| Can it be recovered? | Whole installation restored and compared: schema, rows, files, isolation, reports | `scripts/verify_recovery.sh --sample` |
| How far does it scale? | Up to 50,000 activities, 60,000 invoices, 150 simulated users | [PERFORMANCE.md](PERFORMANCE.md) |
| Known vulnerabilities? | No fixable one of high or critical severity in packages and images on the day of the check | CI |

## Before a pilot

| What | Who |
|---|---|
| A server, a domain, TLS and secrets | Owner |
| A mail account, or handing over invitation links by hand | Owner |
| Someone who receives alerts (Alertmanager) | Owner |
| Turn on separation of duties and required two-step verification in the organization | Administrator |
| A backup and `verify_recovery.sh` on that server | Operator |

## Before a general release

| Blocker | Why it cannot be closed here |
|---|---|
| Independent security review | Needs an outside party |
| Trial on a real project | Limits of the insight rules, forms and wording are untested by site staff |
| Schedule files exported by a real P6 | None were available; only files written for the tests |
| Language model, mail provider and S3 service in operation | Need accounts; tested against simulations only |
| Cloudflare set-up | Never deployed |
| Test with people who use screen readers; Persian reviewed by a professional; Safari, Firefox and real phones | Need people and devices |

## Accepted limits

- No model viewer, resource levelling, single sign-on or permissions on single documents.
- Virus scanning, two-step verification for everyone and separation of duties are off until someone turns them on.
- Offline changes are sent only while the app is open, and are not encrypted on the device.
- Going back to an older version means restoring a backup.
- If the database refuses a record after its file was stored, the file can remain without a record. It wastes space and is
  not reachable.
- With 50,000 activities each edit takes about 5 seconds.
