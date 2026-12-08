"""Fail on unexpected tracked credentials/large private artifacts before packaging."""
from pathlib import Path
import re
import subprocess

paths = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
patterns = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{40,}"),
    re.compile(r"AKIA[A-Z0-9]{16}"),
]
errors = []
for filename in filter(None, paths):
    path = Path(filename)
    if (path.name == ".env" or path.suffix in {".dump", ".gguf", ".safetensors", ".pem", ".key"}
            or any(part in {"backups", "uploads", "node_modules", ".next"} for part in path.parts)):
        errors.append(filename)
        continue
    if filename == "scripts/verify_source.py" or not path.is_file():
        continue
    if path.stat().st_size > 5 * 1024 * 1024:
        errors.append(filename)
        continue
    try:
        content = path.read_text(encoding="utf-8")
    except (UnicodeError, OSError):
        continue
    if any(pattern.search(content) for pattern in patterns):
        errors.append(filename)
if errors:
    raise SystemExit("Unexpected sensitive source patterns/paths: " + ", ".join(errors))
print("Tracked source hygiene checks passed (limited pattern scan, not an independent security audit).")
