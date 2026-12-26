# Backup and recovery

For a Compose installation:

```bash
scripts/backup.sh /var/backups/wanger          # prints the new directory
```

It contains the database, the files and their checksums. **Keep `WANGER_SECRET_KEY` separately**; without it, stored
webhook secrets cannot be read. Copy backups to another place and encrypt them: they contain everything.

## Restore

Into a new, empty installation:

```bash
docker compose up -d --wait postgres
scripts/restore.sh /var/backups/wanger/20260101T000000Z
docker compose up -d --wait
```

The script checks the checksums and refuses an installation that has accounts. To rehearse beside a running system, set
`COMPOSE_PROJECT_NAME` and `WEB_PORT` to other values.

## Tested

On 26 December 2026 a small installation (6 accounts, 3 projects) was backed up and restored into a second one. Row
counts matched, all 87 row-level-security policies were present and the restored system reported ready. That is a check
of the procedure, not of recovery time with real volumes.

## Advice

- Schedule it daily, and rehearse a restore every three months.
- For less than a day of possible loss, add PostgreSQL point-in-time recovery or use a managed database that has it.
- With S3 storage the script does not copy files. Turn on versioning in the bucket.
- Files and database are copied one after the other, so a file uploaded in between may be missing its record. That is harmless.
