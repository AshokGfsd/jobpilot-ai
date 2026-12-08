"""Set an exact trusted browser origin without replacing secrets or changing bind addresses."""
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

root = Path(__file__).resolve().parents[1]
env = root / ".env"
if not env.is_file():
    raise SystemExit("Run setup.sh first.")
raw = input("Paste the full JobPilot browser URL (https://...): ").strip()
try:
    p = urlsplit(raw)
    port = p.port
except ValueError:
    raise SystemExit("Invalid URL.") from None
if (p.scheme != "https" or not p.hostname or p.username is not None
        or p.password is not None or not re.fullmatch(r"[a-zA-Z0-9.-]+", p.hostname)
        or not p.netloc or any(c.isspace() for c in raw)):
    raise SystemExit("Use the trusted HTTPS browser URL, not an HTTP public URL.")
origin = "https://" + p.hostname.lower() + (f":{port}" if port and port != 443 else "")
changes = {"JOBPILOT_PUBLIC_ORIGIN": origin, "COOKIE_SECURE": "true"}
lines = env.read_text().splitlines()
lines = [line for line in lines if not any(re.match(r"^\s*(?:export\s+)?" + key + r"\s*=", line) for key in changes)]
lines.extend(f"{key}={value}" for key, value in changes.items())
fd, tmp = tempfile.mkstemp(prefix=".env-origin-", dir=root)
try:
    with os.fdopen(fd, "w") as out:
        out.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, env)
finally:
    if os.path.exists(tmp):
        os.unlink(tmp)
print("Trusted origin configured:", origin)
print("Secure cookies enabled; existing bind, password and data preserved.")
