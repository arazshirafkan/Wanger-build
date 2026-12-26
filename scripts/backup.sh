#!/usr/bin/env bash
# Backs up the database and the uploaded files of a Compose installation.
#   scripts/backup.sh /var/backups/wanger
# Dumps run as the database superuser: the application role only sees rows of the organization it is working for,
# so a dump taken with it would be empty.
set -euo pipefail
target="${1:?usage: backup.sh DIRECTORY}/$(date -u +%Y%m%dT%H%M%SZ)"
umask 077
mkdir -p "$target"
docker compose exec -T postgres pg_dump -U postgres --format=custom wanger > "$target/database.dump"
docker compose run --rm --no-deps -T --entrypoint tar api -C /data/files -czf - . > "$target/files.tar.gz"
(cd "$target" && sha256sum database.dump files.tar.gz > SHA256SUMS)
echo "$target"
