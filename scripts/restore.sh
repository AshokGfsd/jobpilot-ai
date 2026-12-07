#!/bin/sh
set -eu
[ "$#" = 2 ] || { echo 'Usage: sh scripts/restore.sh backup.dump fresh_database_name'; exit 2; }
case "$2" in ''|*[!a-zA-Z0-9_]*|jobpilot|postgres|template*) echo 'Choose a new database name'; exit 2;; esac
docker compose exec -T postgres pg_restore --list < "$1" >/dev/null
docker compose exec -T postgres createdb -U jobpilot "$2"
docker compose exec -T postgres pg_restore -U jobpilot --single-transaction --no-owner -d "$2" < "$1"
echo "Restored into $2. Inspect it before switching databases."
