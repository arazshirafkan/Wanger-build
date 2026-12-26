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
4. `docker compose up --build -d --wait`
5. Check `https://build.example.com/api/v1/ready`, then create the first account.
6. Configure e-mail, schedule [backups](BACKUP_AND_RECOVERY.md), and try a restore.

## Interface on Cloudflare Pages, API elsewhere

Build command `npm ci && npm run build` in `apps/web`, output `dist`. `functions/api/[[path]].js` passes `/api` to the
address in the `API_ORIGIN` variable, so the browser still sees one origin and cookies keep working. `public/_headers`
sets the security headers. Run the API container, worker and PostgreSQL on any host. Check Cloudflare's upload limit for
your plan against `WANGER_MAX_UPLOAD_MB`.

## Other platforms

The API image needs PostgreSQL, a private bucket or a volume, and the environment. Run
`alembic upgrade head` before each release and `python -m wanger.worker` once or more. Managed databases must give the
application an ordinary role; see [TENANT_ISOLATION.md](TENANT_ISOLATION.md).

## Health and logs

`/api/v1/health` says that the process runs; `/api/v1/ready` checks the database, its schema and its role. Logs are JSON
lines with a request id that also appears in error messages. Metrics and tracing are not included.

## Updates

Back up, build, run migrations, restart. Open browsers offer the new version. To go back, restore the backup: database
downgrades are not supported for releases with data changes.
