#!/usr/bin/env bash
# Backs up the database and the uploaded files of a Compose installation.
#   scripts/backup.sh /var/backups/wanger
# BACKUP_PASSPHRASE_FILE=FILE  encrypts both with GnuPG (AES-256). Keep the passphrase away from the backups.
# BACKUP_KEEP_DAYS=N           afterwards deletes backups older than N days, but never the three newest.
# Dumps run as the database superuser: the application role only sees rows of the organization it is working for,
# so a dump taken with it would be empty.
set -euo pipefail
root="${1:?usage: backup.sh DIRECTORY}"
target="$root/$(date -u +%Y%m%dT%H%M%SZ)"
umask 077
mkdir -p "$target.partial"
if [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
  end=.gpg
  seal() { gpg --batch --quiet --symmetric --cipher-algo AES256 --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE"; }
else
  end=""
  seal() { cat; }
  echo "This backup is not encrypted. Set BACKUP_PASSPHRASE_FILE before it leaves this machine." >&2
fi
docker compose exec -T postgres pg_dump -U postgres --format=custom wanger | seal > "$target.partial/database.dump$end"
docker compose run --rm --no-deps -T --entrypoint tar api -C /data/files -czf - . | seal > "$target.partial/files.tar.gz$end"
(cd "$target.partial" && sha256sum -- * > SHA256SUMS)
mv "$target.partial" "$target" # a directory with its final name is always complete

if [ -n "${BACKUP_KEEP_DAYS:-}" ]; then
  # Only directories that this script made: its name pattern, with its checksum file inside.
  oldest="$(date -u -d "-$BACKUP_KEEP_DAYS days" +%Y%m%dT%H%M%SZ)"
  find "$root" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended -regex '.*/[0-9]{8}T[0-9]{6}Z' | sort | head -n -3 |
    while read -r old; do
      if [[ "$(basename "$old")" < "$oldest" && -f "$old/SHA256SUMS" ]]; then rm -r -- "$old"; echo "Deleted $old" >&2; fi
    done
fi
echo "$target"
