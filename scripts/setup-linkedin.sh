#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(dirname "$(realpath "$0")")/.."
[ -f .env ] || { echo "Run bash setup.sh first."; exit 1; }
D=(docker)
if ! docker info >/dev/null 2>&1; then D=(sudo docker); fi
"${D[@]}" info >/dev/null
C=("${D[@]}" compose -f docker-compose.yml -f docker-compose.low-resource.yml --profile linkedin)
case "${1:-install}" in
  install)
    python3 scripts/configure-linkedin.py
    root=$("${D[@]}" info --format '{{.DockerRootDir}}')
    free_kb=$(df -Pk "$root" | awk 'NR==2 {print $4}')
    if [ -d /var/lib/containerd ]; then
      other=$(df -Pk /var/lib/containerd | awk 'NR==2 {print $4}')
      [ "$other" -ge "$free_kb" ] || free_kb="$other"
    fi
    if ! "${D[@]}" image inspect stickerdaniel/linkedin-mcp-server:4.32.0 >/dev/null 2>&1; then
      [ "$free_kb" -ge 3145728 ] || { echo "Need at least 3 GiB free Docker storage before pulling the browser image. No data removed."; exit 1; }
    fi
    "${C[@]}" pull linkedin-mcp
    bash setup.sh
    "${C[@]}" up -d --no-build --wait --wait-timeout 180 linkedin-mcp
    echo "Connector installed. Authorized sign-in: bash scripts/setup-linkedin.sh login"
    ;;
  login)
    python3 scripts/configure-linkedin.py --check
    "${C[@]}" stop linkedin-mcp
    restart(){ "${C[@]}" up -d --no-build linkedin-mcp >/dev/null; }
    trap restart EXIT
    echo "Private login viewer on 127.0.0.1:6080. Access remotely through a trusted SSH tunnel."
    echo "Open the complete private URL printed below. Never share its token."
    "${C[@]}" run --rm --no-deps -p 127.0.0.1:6080:6080 linkedin-mcp --login --login-viewer
    ;;
  status)
    "${C[@]}" ps linkedin-mcp
    "${C[@]}" exec -T celery-worker python -m app.mcp_probe LinkedIn
    ;;
  *) echo "Usage: bash scripts/setup-linkedin.sh [install|login|status]"; exit 2 ;;
esac
