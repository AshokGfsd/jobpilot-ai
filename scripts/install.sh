#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] || python3 scripts/init_env.py
docker compose up -d --build
