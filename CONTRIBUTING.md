# Contributing

Set up with [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md). For a large change, open an issue first.

## Before a pull request

```bash
cd apps/api && uv run ruff check . ../../scripts && uv run mypy wanger && uv run pytest
uv run python ../../scripts/i18n_keys.py --check
cd ../web && npm run lint && npm test && npm run build && npm run e2e
```

## Rules

- A feature is finished when it stores real records, checks permissions, handles errors and has tests. A screen is not
  a feature.
- No country, currency, tax or calendar in the code.
- Money and quantities are decimals, never floating point. Cost stages are never added together.
- Insights name their records, method and assumptions. Do not call a rule a prediction.
- New tenant tables need a row-level-security policy.
- Every text needs its Persian translation. Interface changes must work by keyboard, at phone width and right to left.
- No sample data in the application, no secrets in Git, no skipped tests.
- Record decisions that are hard to reverse in `docs/adr`. Update `ROADMAP.md` and `CHANGELOG.md`.
