"""Configure a private opt-in connector without replacing existing credentials."""
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env = root / ".env"
if not env.is_file():
    raise SystemExit("Run setup.sh first.")
lines = env.read_text().splitlines()
settings = {}
for line in lines:
    match = re.match(r"^\s*(?:export\s+)?([A-Z0-9_]+)\s*=(.*)$", line)
    if match:
        settings[match[1]] = match[2].strip()

def permitted_ref(value):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{2,199}",value))

def token_valid(value):
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{32,256}",value))

if sys.argv[1:] == ["--check"]:
    if (settings.get("LINKEDIN_MCP_ENABLED") != "1" or settings.get("LINKEDIN_MCP_DOCKER") != "1"
            or not permitted_ref(settings.get("LINKEDIN_MCP_PERMISSION_REF",""))
            or not token_valid(settings.get("LINKEDIN_MCP_TOKEN",""))
            or settings.get("LINKEDIN_MCP_URL") != "http://linkedin-mcp:8080/mcp"):
        raise SystemExit("Run authorized install first.")
    raise SystemExit(0)
if sys.argv[1:]:
    raise SystemExit("Unknown option")
print("LinkedIn restricts unauthorized automated access. Enable only with documented permission for this workflow.")
permission = settings.get("LINKEDIN_MCP_PERMISSION_REF","")
if not permitted_ref(permission):
    permission = input("Documented authorization reference (blank to cancel): ").strip()
if not permitted_ref(permission):
    raise SystemExit("Authorization reference required; no changes made.")
token = settings.get("LINKEDIN_MCP_TOKEN","")
if not token_valid(token):
    token = secrets.token_urlsafe(48)
profiles = settings.get("COMPOSE_PROFILES","").strip("'\"").split(",")
profiles = ",".join(dict.fromkeys([p for p in profiles if p]+["linkedin"]))
if not re.fullmatch(r"[A-Za-z0-9_,.-]+",profiles):
    raise SystemExit("Existing COMPOSE_PROFILES value requires manual review.")
updates = {"LINKEDIN_MCP_ENABLED":"1","LINKEDIN_MCP_DOCKER":"1",
           "LINKEDIN_MCP_URL":"http://linkedin-mcp:8080/mcp","LINKEDIN_MCP_TOKEN":token,
           "LINKEDIN_MCP_PERMISSION_REF":permission,"COMPOSE_PROFILES":profiles}
lines = [line for line in lines if not any(re.match(r"^\s*(?:export\s+)?"+key+r"\s*=",line) for key in updates)]
lines.extend(f"{key}={value}" for key,value in updates.items())
fd,temporary = tempfile.mkstemp(prefix=".env-linkedin-",dir=root)
try:
    with os.fdopen(fd,"w") as out:
        out.write("\n".join(lines)+"\n")
    os.chmod(temporary,0o600)
    os.replace(temporary,env)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
print("Private connector configured. Existing credentials preserved.")
