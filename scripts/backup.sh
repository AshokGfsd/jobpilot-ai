#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
tmp=$(mktemp backups/jobpilot-XXXXXX)
trap 'rm -f "$tmp"' EXIT
docker compose exec -T postgres pg_dump -U jobpilot -d jobpilot -Fc > "$tmp"
docker compose exec -T postgres pg_restore --list < "$tmp" >/dev/null
mv "$tmp" "$tmp.dump"
echo "Backup saved to $tmp.dump"
