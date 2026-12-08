#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(dirname "$(realpath "$0")")"
ROOT="$PWD"
RECOVER=0
case "${1:-}" in "") ;; --recover-build-cache) RECOVER=1 ;; *) echo "Usage: bash setup.sh [--recover-build-cache]"; exit 2 ;; esac
die(){ printf '\nERROR: %s\n' "$*" >&2; exit 1; }
info(){ printf '\n==> %s\n' "$*"; }
trap 'printf "\nSetup stopped at line %s. Existing data and volumes were not removed.\n" "$LINENO" >&2' ERR
[ "$(uname -s)" = Linux ] || die "Run on a Linux host."
[ -f docker-compose.yml ] && [ -f docker-compose.low-resource.yml ] || die "Run this script from the JobPilot repository."
SUDO=()
if [ "$(id -u)" != 0 ]; then
  command -v sudo >/dev/null || die "sudo is required if Docker/dependencies need installation."
  SUDO=(sudo)
fi
install_packages(){
  command -v apt-get >/dev/null || die "Automatic dependency install supports Debian/Ubuntu only."
  "${SUDO[@]}" apt-get update
  "${SUDO[@]}" apt-get install -y "$@"
}
if ! command -v python3 >/dev/null || ! command -v curl >/dev/null; then
  install_packages python3 curl ca-certificates
fi
if ! command -v docker >/dev/null; then
  info "Installing Docker engine"
  install_packages docker.io
fi
if ! docker compose version >/dev/null 2>&1; then
  info "Installing Docker Compose v2"
  "${SUDO[@]}" apt-get update
  for pkg in docker-compose-plugin docker-compose-v2 docker-compose; do
    if apt-cache show "$pkg" >/dev/null 2>&1; then
      "${SUDO[@]}" apt-get install -y "$pkg" || continue
      docker compose version >/dev/null 2>&1 && break
    fi
  done
fi
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 plugin is required; install it for your Linux distribution."
D=(docker)
if ! docker info >/dev/null 2>&1; then
  if command -v systemctl >/dev/null; then
    "${SUDO[@]}" systemctl start docker || true
  fi
  if ! docker info >/dev/null 2>&1; then
    D=("${SUDO[@]}" docker)
    "${D[@]}" info >/dev/null 2>&1 || die "Cannot access Docker daemon."
  fi
fi
C=("${D[@]}" compose --project-directory "$ROOT" -f "$ROOT/docker-compose.yml" -f "$ROOT/docker-compose.low-resource.yml")
"${C[@]}" up --help | grep -q -- '--wait' || die "Upgrade Compose v2 to a version supporting --wait."
info "Checking CPU, RAM and Docker disk"
getconf _NPROCESSORS_ONLN
free -h
docker_root=$("${D[@]}" info --format '{{.DockerRootDir}}')
free_storage_kb(){
  local n v
  n=$("${SUDO[@]}" df -Pk "$docker_root" | awk 'NR==2 {print $4}')
  if "${SUDO[@]}" test -d /var/lib/containerd; then
    v=$("${SUDO[@]}" df -Pk /var/lib/containerd | awk 'NR==2 {print $4}')
    [ "$v" -ge "$n" ] || n="$v"
  fi
  printf '%s\n' "$n"
}
if [ "$RECOVER" = 1 ]; then
  info "Removing unused Docker build cache (no containers or volumes)"
  "${D[@]}" builder prune -f
  if "${D[@]}" image inspect ollama/ollama:latest >/dev/null 2>&1 && [ -z "$("${D[@]}" ps -aq --filter ancestor=ollama/ollama:latest)" ]; then
    info "Removing unused full Ollama image; CPU-only image will replace it"
    "${D[@]}" image rm ollama/ollama:latest || true
  fi
fi
free_kb=$(free_storage_kb)
printf 'Available Docker storage: %s MiB\n' "$((free_kb / 1024))"
if [ ! -f .env ]; then
  if "${D[@]}" volume ls --format '{{.Name}}' | grep -qx jobpilot_pgdata; then
    die "Existing JobPilot database volume found but this checkout has no .env. Use the original checkout/configuration; do not regenerate its credentials."
  fi
  [ "$free_kb" -ge 7340032 ] || die "Fresh compact CPU installation requires at least 7 GiB free (10+ GiB recommended)."
  info "Generating private credentials and CPU configuration"
  python3 scripts/init_env.py
  python3 - <<'PY'
from pathlib import Path
p = Path(".env")
s = p.read_text()
for a,b in [("OLLAMA_MODEL=qwen3:8b","OLLAMA_MODEL=qwen3:4b"),
            ("OLLAMA_CONTEXT_LENGTH=8192","OLLAMA_CONTEXT_LENGTH=4096"),
            ("OLLAMA_CONCURRENCY=2","OLLAMA_CONCURRENCY=1"),
            ("AUTO_MEMORY_INDEX=0","AUTO_MEMORY_INDEX=1"),
            ("MCP_WORKFLOW_ENABLED=0","MCP_WORKFLOW_ENABLED=1"),
            ("AUTO_ONLINE_DISCOVERY=0","AUTO_ONLINE_DISCOVERY=1")]:
    s = s.replace(a,b)
p.write_text(s)
PY
else
  info "Preserving existing .env and credentials"
fi
if ! grep -q "^AUTO_ONLINE_DISCOVERY=" .env; then
  printf "\nAUTO_ONLINE_DISCOVERY=1\n" >> .env
fi
chmod 600 .env
"${C[@]}" config --quiet
info "Building shared backend image ONCE (no test-only Playwright)"
[ "$(free_storage_kb)" -ge 1048576 ] || die "Insufficient free storage. Rerun with --recover-build-cache or free disk safely."
COMPOSE_PARALLEL_LIMIT=1 "${C[@]}" build --build-arg INCLUDE_TEST_DEPS=0 backend
info "Building frontend"
COMPOSE_PARALLEL_LIMIT=1 "${C[@]}" build frontend
info "Building compact CPU-only Ollama image"
COMPOSE_PARALLEL_LIMIT=1 "${C[@]}" build ollama
info "Starting prebuilt services and applying migrations"
"${C[@]}" up -d --no-build --wait --wait-timeout 600
info "Installing local Ollama models (existing models are reused)"
for model in qwen3:4b bge-m3; do
  if ! "${C[@]}" exec -T ollama ollama list | awk 'NR>1 {print $1}' | grep -Fxq "$model"; then
    if ! "${C[@]}" exec -T ollama ollama list | awk 'NR>1 {print $1}' | grep -Fxq "$model:latest"; then
      available=$(free_storage_kb)
      need=3670016
      [ "$model" != "bge-m3" ] || need=2097152
      [ "$available" -ge "$need" ] || die "Insufficient storage for $model; existing services remain intact. Free space safely and rerun."
      "${C[@]}" exec -T ollama ollama pull "$model"
    fi
  fi
done
info "Verifying database-backed API and model availability"
"${C[@]}" exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=10).read().decode())"
"${C[@]}" exec -T ollama ollama list
"${C[@]}" ps
info "Setup complete"
printf 'Project: %s\n' "$ROOT"
printf 'Default private URL: http://127.0.0.1:8080 (check .env if customized)\n'
printf 'Login password (read privately): grep "^JOBPILOT_PASSWORD=" "%s/.env"\n' "$ROOT"
printf 'Remote access: SSH tunnel or trusted HTTPS. Do not expose plain HTTP publicly.\n'
printf 'Saved UI model setting may need qwen3:4b and bge-m3 selected in Settings.\n'
printf 'Optional employer/mail/Telegram credentials are not provisioned. No live submission test was run.\n'
printf 'Optional live model benchmark: cd "%s" && sh scripts/benchmark.sh\n' "$ROOT"
