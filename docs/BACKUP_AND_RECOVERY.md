# Backup and recovery

For a Compose installation:

```bash
export BACKUP_PASSPHRASE_FILE=/root/wanger-passphrase   # encrypts with GnuPG, AES-256
export BACKUP_KEEP_DAYS=30                               # optional; the three newest are always kept
scripts/backup.sh /var/backups/wanger                    # prints the new directory
```

It contains the database, the files and their checksums. A directory whose name ends in `.partial` was interrupted and is
not a backup. **Keep the passphrase and `WANGER_SECRET_KEY` somewhere else**: without the first a backup cannot be opened,
without the second stored webhook secrets and two-step verification cannot be read. Copy backups to another place.

## Restore

Into a new, empty installation:

```bash
docker compose up -d --wait postgres
scripts/restore.sh /var/backups/wanger/20260101T000000Z
docker compose up -d --wait
```

Before it changes anything the script checks the checksums and the passphrase, and refuses an installation that has
accounts.

## Prove that it works

```bash
scripts/verify_recovery.sh            # reads the running installation, restores into a second, temporary one
scripts/verify_recovery.sh --sample   # for test installations: also signs in and compares reports
```

A backup command that succeeds proves nothing, so this compares both sides: the whole schema with its constraints,
indexes, triggers, policies and grants; the database role; every row of every table by checksum; every file; and that each
organization still sees only its own rows. With `--sample` it also compares reports of two organizations as a user, opens a
document, and checks that one cannot open the other's. CI runs it on every push. Nobody should be working meanwhile.

**Last local result, 27 December 2026:** 103 tables with 548,500 rows, 97 policies, 385 foreign keys, 380 indexes and
58 files (173 MB, unencrypted) were identical. 96 tables × 20 organizations showed no foreign row. Backup took 10 seconds;
restore, comparison and start 34. In earlier runs a wrong passphrase, a damaged file and an occupied installation were
refused. Your volumes differ, so time your own rehearsal.

The first version of the restore script had lost the default rights on the schema. This check found it.

## Advice

- Back up daily, and rehearse every three months with `verify_recovery.sh`.
- For less than a day of possible loss, add PostgreSQL point-in-time recovery or use a managed database that has it.
- With S3 storage the script does not copy files. Turn on versioning in the bucket.
- Files and database are copied one after the other, so a file uploaded in between may be missing its record. That is harmless.
