#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(id -u)" != 0 ]] || { echo "Run as the Chromium desktop user, not root."; exit 1; }
[[ -f .env ]] || { echo "Run the regular JobPilot setup first."; exit 1; }
command -v npx >/dev/null || { echo "Node.js and npm are required on the desktop host."; exit 1; }
[[ -f "$HOME/.config/chromium/DevToolsActivePort" ]] || { echo "Enable remote debugging in Chromium first."; exit 1; }
for dir in .local .local/browser-bridge; do
  [[ ! -L "$dir" ]] || { echo "Unsafe bridge directory."; exit 1; }
  if [[ ! -d "$dir" ]]; then mkdir -p "$dir"; fi
  if [[ ! -O "$dir" ]]; then sudo chown "$(id -u):$(id -g)" "$dir"; fi
done
chmod 711 .local/browser-bridge
python3 - <<'PY'
from pathlib import Path
import os, re, secrets, tempfile
p=Path(".env")
lines=p.read_text().splitlines()
entries=[x for x in lines if x.startswith("BROWSER_BRIDGE_TOKEN=")]
if len(entries)==1 and re.fullmatch(r"[a-f0-9]{64}",entries[0].split("=",1)[1]):
    p.chmod(0o600)
else:
    lines=[x for x in lines if not x.startswith("BROWSER_BRIDGE_TOKEN=")]
    lines.append("BROWSER_BRIDGE_TOKEN="+secrets.token_hex(32))
    fd,tmp=tempfile.mkstemp(prefix=".env-browser-",dir=".")
    with os.fdopen(fd,"w") as f: f.write("\n".join(lines)+"\n")
    os.replace(tmp,p)
PY
if docker info >/dev/null 2>&1; then D=(docker); else D=(sudo docker); fi
"${D[@]}" compose -f docker-compose.yml -f docker-compose.low-resource.yml up -d --no-deps --build backend frontend
echo "Keep this terminal open. Connect Browser from JobPilot Sources. Ctrl+C disconnects the bridge."
exec python3 -B scripts/browser-bridge.py
