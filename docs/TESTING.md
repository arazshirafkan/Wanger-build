# Testing

| Suite | Command | Covers |
|---|---|---|
| API | `cd apps/api && uv run pytest` | Rules, permissions, isolation, migrations, and the 16-step acceptance workflow, on real PostgreSQL |
| Coverage | `uv run pytest --cov=wanger` | CI fails below 90 % |
| Static | `uv run ruff check . ../../scripts`, `uv run mypy wanger` | |
| Interface | `cd apps/web && npm test` | Number and date handling, offline queue, translation completeness |
| Static | `npm run lint`, `npm run typecheck` | |
| Browser | `npm run e2e` | The workflow with two people, accounts and two-step verification, offline work, and every page in both languages on desktop, tablet and phone |
| Recovery | `scripts/verify_recovery.sh --sample` | Backup, restore into a second installation, and comparison of schema, rows, files, reports and isolation |
| Alerts | `promtool test rules infrastructure/monitoring/alerts.test.yml` | Each alert fires and stays quiet when it should |
| Images | `grype` on both images | Known vulnerabilities that have a fix |
| Dependencies | `uv run pip-audit --skip-editable`, `npm audit` | Known vulnerabilities |

Tests need a role that may create databases; each worker gets its own (`wanger_test_*`).

**Browser tests** start their own servers on ports 8175 and 4175. Build the interface first and point
`WANGER_DATABASE_URL` at a separate database. To test the containers instead, set `E2E_URL=http://localhost:8080`; use a
disposable installation with `WANGER_RATE_LIMIT_ENABLED=false`. Testing the containers matters: it found a
Content-Security-Policy violation that the development servers do not show.

The page tests fail on accessibility violations (axe, WCAG 2 A and AA), console errors, sideways scrolling and
untranslated text. Automated checks find only part of accessibility problems; there has been no test with
screen-reader users.

`uv run pytest -n 3` runs the API tests in parallel.

**Performance.** `scripts/benchmark.py` times requests on a schedule of any size; `scripts/load_test.py` measures large
registers, many users, and edits in the same moment. Results are in [PERFORMANCE.md](PERFORMANCE.md).

**Not covered:** a real mail provider (a small SMTP server in the tests stands in), a real S3 service (simulated with moto),
a real language model, Safari and Firefox, real phones, files exported by a real P6 installation, and hours of continuous
load.
