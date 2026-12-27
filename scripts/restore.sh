#!/usr/bin/env bash
# Restores a backup made by backup.sh into an EMPTY Compose installation (new volumes). It refuses to touch one that
# already has accounts. An encrypted backup needs BACKUP_PASSPHRASE_FILE.
#   docker compose up -d postgres && scripts/restore.sh /var/backups/wanger/20260101T000000Z && docker compose up -d
set -euo pipefail
source="${1:?usage: restore.sh BACKUP_DIRECTORY}"
(cd "$source" && sha256sum --check --quiet SHA256SUMS)
end=""; open() { cat; }
if [ -f "$source/database.dump.gpg" ]; then
  end=.gpg
  : "${BACKUP_PASSPHRASE_FILE:?this backup is encrypted, set BACKUP_PASSPHRASE_FILE}"
  open() { gpg --batch --quiet --decrypt --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE"; }
  # Read both to the end first: a wrong passphrase or a damaged file must be found before anything is changed.
  for part in database.dump files.tar.gz; do open < "$source/$part$end" > /dev/null; done
fi
sql() { docker compose exec -T postgres psql -U postgres -d wanger -tA "$@"; }
if [ "$(sql -c "select to_regclass('public.users') is not null")" = t ] && [ "$(sql -c 'select count(*) from users')" != 0 ]; then
  echo "This installation already has accounts. Restore into a new one." >&2
  exit 1
fi
# A new database, exactly as infrastructure/postgres/init.sh makes it. Re-creating only the schema would lose its default rights.
docker compose exec -T postgres psql -U postgres -q -v ON_ERROR_STOP=1 -c 'drop database wanger with (force)' -c 'create database wanger owner wanger'
open < "$source/database.dump$end" | docker compose exec -T postgres pg_restore -U postgres -d wanger --role=wanger --no-owner --exit-on-error
open < "$source/files.tar.gz$end" | docker compose run --rm --no-deps -T --entrypoint tar api -C /data/files -xzf -
echo "Restored $(sql -c 'select count(*) from users') accounts and $(sql -c 'select count(*) from projects') projects."
