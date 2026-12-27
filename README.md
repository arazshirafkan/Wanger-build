# Wanger Build

**Build Smarter. Control Everything. Deliver Better.**

An open construction operating system: plan, estimate, buy, build, check and hand over, with every cost, delay and
decision traceable to its records. For any country, in English and Persian, with or without a connection on site.

> **Status: pre-release (0.1.0).** The workflows below run and are tested. The system has not been deployed publicly,
> used on a real project or independently security-reviewed. See [Release readiness](docs/RELEASE_READINESS.md) for the evidence
> and [ROADMAP.md](ROADMAP.md) for what is missing.

## What makes it different

- **Reasons, not scores.** Each warning shows its records, method, assumptions and next step.
- **Cost stages stay separate.** Budget, commitment, receipt, actual, payment and forecast are never added together.
- **Progress needs evidence** and someone else's approval before the schedule moves.
- **Offline work that never overwrites silently.** Conflicts show both versions.
- **What-if on the real schedule.** See what a late delivery does before deciding.
- **No home country.** Currency, calendar, weekend, units and taxes are settings.
- **Your data is yours.** Exports everywhere, Microsoft Project and P6 schedules, BCF, REST API, signed webhooks, self-hosting, MIT licence.

## Try it

With Docker:

```bash
cp .env.example .env      # fill in the three secrets, see the comments
docker compose up --build --wait
```

Open http://localhost:8080. For labelled sample data, with [uv](https://docs.astral.sh/uv/) installed:

```bash
uv run --project apps/api python scripts/seed_demo.py --url http://localhost:8080
```

Without Docker, see [Local development](docs/LOCAL_DEVELOPMENT.md).

## Built with

React, TypeScript, Vite, Tailwind CSS, TanStack Query and ECharts; FastAPI, Pydantic, SQLAlchemy and Alembic;
PostgreSQL, Redis-compatible Valkey, and disk or S3-compatible storage.

```
apps/api         API, worker, migrations, tests
apps/web         interface, unit tests, browser tests
infrastructure   database set-up and monitoring
scripts          backup, restore, recovery check, sample data, benchmarks, translation keys
docs             documentation and decisions
```

## Documentation

| | |
|---|---|
| Product | [Specification](docs/PRODUCT_SPECIFICATION.md) · [User guide](docs/USER_GUIDE.md) · [Positioning](docs/MARKET_POSITIONING.md) · [Globalization](docs/GLOBALIZATION.md) |
| Design | [Architecture](docs/ARCHITECTURE.md) · [Decisions](docs/adr/README.md) · [Database](docs/DATABASE_DESIGN.md) · [API](docs/API_DESIGN.md) |
| Engines | [Finance](docs/FINANCIAL_MODEL.md) · [Scheduling](docs/SCHEDULING_ENGINE.md) · [Intelligence](docs/CONSTRUCTION_INTELLIGENCE.md) · [Assistant](docs/AI_ARCHITECTURE.md) · [File formats and BIM](docs/INTEROPERABILITY.md) · [Offline](docs/OFFLINE_SYNCHRONIZATION.md) |
| Security | [Controls and limits](docs/SECURITY_ARCHITECTURE.md) · [Tenant isolation](docs/TENANT_ISOLATION.md) · [Reporting](SECURITY.md) |
| Operation | [Release readiness](docs/RELEASE_READINESS.md) · [Deployment](docs/DEPLOYMENT.md) · [Backup](docs/BACKUP_AND_RECOVERY.md) · [Testing](docs/TESTING.md) · [Performance](docs/PERFORMANCE.md) |

## Licence

[MIT](LICENSE). The PDF export embeds the Vazirmatn font under the SIL Open Font License.
