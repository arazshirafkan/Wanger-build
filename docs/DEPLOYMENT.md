# Deployment

**Status: configured, not deployed.** The containers were built and tested locally and in CI. No public installation
exists, and the Cloudflare setup below has not been tried.

## One server with Docker Compose

1. `cp .env.example .env`. Set the two database passwords and `WANGER_SECRET_KEY`.
2. Set `WANGER_ENVIRONMENT=production`, `WANGER_PUBLIC_URL=https://build.example.com` and
   `WANGER_ALLOWED_ORIGINS=["https://build.example.com"]`.
3. Put a proxy that ends TLS in front of port 8080, and block that port from the internet. Set
   `WANGER_TRUSTED_PROXY_HOPS=2`: your proxy and the bundled nginx. A wrong number breaks rate limiting or lets clients
   fake their address.
4. Set `WEB_CONCURRENCY` to about the number of processor cores. Each process opens at most `WANGER_DATABASE_POOL`
   connections (20); the total must stay below PostgreSQL's limit of 100.
5. `docker compose up --build -d --wait`
6. Check `https://build.example.com/api/v1/ready`, then create the first account.
7. Configure e-mail, schedule [backups](BACKUP_AND_RECOVERY.md), and run `scripts/verify_recovery.sh`.

If people from outside your company upload files, add the virus scanner (about 1.5 GB of memory):
`WANGER_ANTIVIRUS_HOST=clamav` and `docker compose --profile antivirus up -d --wait`. While it does not answer, uploads are
refused.

## Interface on Cloudflare Pages, API elsewhere: untested

Build command `npm ci && npm run build` in `apps/web`, output `dist`. `functions/api/[[path]].js` passes `/api` to the
address in the `API_ORIGIN` variable, so the browser still sees one origin and cookies keep working. `public/_headers`
sets the security headers. Run the API container, worker and PostgreSQL on any host. Check Cloudflare's upload limit for
your plan against `WANGER_MAX_UPLOAD_MB`. Treat this as a starting point, not as a production set-up.

## Other platforms

The API image needs PostgreSQL, a private bucket or a volume, and the environment. Run
`alembic upgrade head` before each release and `python -m wanger.worker` once or more. Managed databases must give the
application an ordinary role; see [TENANT_ISOLATION.md](TENANT_ISOLATION.md). Encrypt the connection by adding
`?sslmode=verify-full&sslrootcert=…` to `WANGER_DATABASE_URL`; in Compose the database is reachable only on the internal
network.

## Health, logs and monitoring

`/api/v1/health` says that the process runs; `/api/v1/ready` checks the database, its schema and its role. The worker is
unhealthy when it has not finished a round for 15 minutes. Logs are JSON lines with a request id that also appears in error
messages. There is no distributed tracing.

`/api/v1/metrics` answers a scraper that presents `WANGER_METRICS_TOKEN`. `docker compose --profile monitoring up -d`
starts Prometheus on `127.0.0.1:9090` with alerts for: API down, more than 2 % errors, slow requests, outgoing messages
overdue for 30 minutes, and messages that failed for good. **Nobody is told until you connect a receiver**: add an
Alertmanager with your e-mail or chat to `infrastructure/monitoring/prometheus.yml`.

## Updates and going back

1. `scripts/backup.sh`
2. Get the new version, `docker compose up --build -d --wait`. A one-time container runs the migrations; the API starts only if they succeed.
3. If it does not become healthy, go back: check out the previous version and restore the backup into an empty
   installation. Migrations have a downgrade and tests run it on an empty database, but going back over real data loses
   what the new columns held, so the backup is the supported way.

Open browsers offer the new version. Base images are pinned by digest; Dependabot proposes updates, and CI fails for
known vulnerabilities of high severity that have a fix.
