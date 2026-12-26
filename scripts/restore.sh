#!/usr/bin/env bash
# Restores a backup made by backup.sh into an EMPTY Compose installation (new volumes). It refuses to touch one that
# already has accounts.
#   docker compose up -d postgres && scripts/restore.sh /var/backups/wanger/20260101T000000Z && docker compose up -d
set -euo pipefail
source="${1:?usage: restore.sh BACKUP_DIRECTORY}"
(cd "$source" && sha256sum --check --quiet SHA256SUMS)
sql() { docker compose exec -T postgres psql -U postgres -d wanger -tA "$@"; }
if [ "$(sql -c "select to_regclass('public.users') is not null")" = t ] && [ "$(sql -c 'select count(*) from users')" != 0 ]; then
  echo "This installation already has accounts. Restore into a new one." >&2
  exit 1
fi
sql -q -c 'drop schema public cascade' -c 'create schema public authorization wanger' >/dev/null
docker compose exec -T postgres pg_restore -U postgres -d wanger --role=wanger --no-owner --exit-on-error < "$source/database.dump"
docker compose run --rm --no-deps -T --entrypoint tar api -C /data/files -xzf - < "$source/files.tar.gz"
echo "Restored $(sql -c 'select count(*) from users') accounts and $(sql -c 'select count(*) from projects') projects."
