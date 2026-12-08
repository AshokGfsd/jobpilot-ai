#!/bin/sh
# Read-only host and synthetic model benchmark, no application submissions.
set -eu
cd "$(dirname "$0")/.."
printf '%s\n' "=== Host resources ==="
date -u
getconf _NPROCESSORS_ONLN
free -h
df -h .
printf '%s\n' "=== Compose service resource usage ==="
docker compose ps
ids=$(docker compose ps -q)
if [ -n "$ids" ]; then
  docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}' $ids
fi
printf '%s\n' "=== Synthetic Ollama structured output and embedding checks ==="
docker compose exec -T backend python -m app.benchmark
