# Local development

Needs Python 3.12 or later with [uv](https://docs.astral.sh/uv/), Node.js 24, and PostgreSQL 16 or later.

```bash
# database: an ordinary role, as in production (createdb is for the tests)
sudo -u postgres psql -c "create role wanger login createdb password 'wanger'" -c "create database wanger owner wanger"

# API on http://localhost:8000, reference at /api/v1/docs
cd apps/api
uv sync
uv run alembic upgrade head
uv run uvicorn wanger.main:app --reload

# interface on http://localhost:5173
cd apps/web
npm ci
npm run dev

# e-mail and webhooks, if you work on them
cd apps/api && uv run python -m wanger.worker
```

Sample data: `uv run --project apps/api python scripts/seed_demo.py --url http://localhost:8000`. It prints the sign-in.

Everything in containers: `cp .env.example .env`, fill in the three secrets, `docker compose up --build`, open
http://localhost:8080.

## Common changes

**A new register or field.** Edit the model in `models/`, declare it in `services/registry.py`, create a migration
(`uv run alembic revision --autogenerate -m "…"`) and, for a new tenant table, add its row-level-security policy. The
interface picks it up from the metadata.

**New text.** Write it in English in the code, run `uv run --project apps/api python scripts/i18n_keys.py`, and add the
Persian text to `apps/web/src/locales/fa.json`.
