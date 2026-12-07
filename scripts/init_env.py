"""Generate local development credentials without overwriting existing configuration."""
from pathlib import Path
import os
import secrets
import sys

root = Path(__file__).resolve().parents[1]
target = Path(sys.argv[1]) if len(sys.argv) == 2 else root / ".env"
content = (root / ".env.example").read_text()
for key in ("JOBPILOT_PASSWORD", "JWT_SECRET", "MCP_TOKEN", "POSTGRES_PASSWORD"):
    content = content.replace(f"{key}=\n", f"{key}={secrets.token_urlsafe(36)}\n")
with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as out:
    out.write(content)
print("Created local configuration. Read JOBPILOT_PASSWORD there to sign in.")
