# Deployment Guide

This guide covers local development, Linux/Instabox deployment, CPU vs GPU Compose configurations, Caddy HTTPS, local model initialization, and PostgreSQL backup/restore procedures.

---

## Environment Differences: Windows Dev vs Linux / Container

| Aspect | Local Windows Dev / Test Host | Docker Compose (Linux Containers) |
|---|---|---|
| **Runtime** | Python 3.12 `.venv` + SQLite tests | 10 Compose services: Debian Bookworm (`migrate`, `mcp-server`, `backend`, `celery-worker`, `celery-beat`, `frontend`), Alpine (`redis`, `caddy`), plus `postgres` (`pgvector/pgvector:pg16`) and `ollama` (`ollama/ollama:latest`) |
| **PDF Export (WeasyPrint)** | Native Pango/HarfBuzz libraries are typically absent (`test_pdf_roundtrip_with_native_pango` skips; `503` if PDF requested outside container) | `backend/Dockerfile` installs `libpango-1.0-0`, `libpangoft2-1.0-0`, `fonts-dejavu-core`, `libharfbuzz-subset0` for full PDF export |
| **Document Parser Sandbox** | `python -I document_worker.py` enforces 12s timeout, 5 MiB upload, 20 MiB ZIP cap | Additionally enforces Linux `RLIMIT_AS` (384 MiB) and `RLIMIT_CPU` (8s) |
| **Database** | SQLite in unit/API tests (`TEST_POSTGRES_URL` optional for migration suite) | PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`), migrated automatically by `migrate` service (`alembic upgrade head`) |

---

## 1. Environment Configuration (`.env`)

Generate `.env` from [`.env.example`](.env.example) using [`scripts/init_env.py`](scripts/init_env.py):

```sh
python3 scripts/init_env.py
```

`init_env.py`:
- Uses `os.O_CREAT | os.O_EXCL | os.O_WRONLY` with permissions `0o600` (fails safely instead of overwriting an existing `.env`).
- Generates 36-byte `secrets.token_urlsafe(36)` secrets for `JOBPILOT_PASSWORD`, `POSTGRES_PASSWORD`, `JWT_SECRET`, and `MCP_TOKEN`.

Default non-secret settings in `.env.example`:

```dotenv
PUBLIC_BIND=127.0.0.1
HTTP_PORT=8080
HTTPS_PORT=8443
SITE_ADDRESS=:80
COOKIE_SECURE=false
OLLAMA_MODEL=qwen3:8b
OLLAMA_EMBEDDING_MODEL=bge-m3
OLLAMA_CONTEXT_LENGTH=8192
OLLAMA_CONCURRENCY=2
```

> [!WARNING]
> Keep `.env`, uploaded files, database dumps (`backups/`), and model weights out of Git and source archives.

---

## 2. Starting the Stack (CPU vs GPU)

### Standard CPU Deployment

```sh
sh scripts/install.sh
```

Or run manually:

```sh
python3 scripts/init_env.py   # first time only
docker compose up -d --build
```

### NVIDIA GPU Deployment (Linux / Instabox with NVIDIA Container Toolkit)

Combine [`docker-compose.yml`](docker-compose.yml) with [`docker-compose.gpu.yml`](docker-compose.gpu.yml):

```sh
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

This reserves all available NVIDIA GPUs (`capabilities: [gpu]`) for the `ollama` service.

---

## 3. Caddy & HTTPS Configuration

[`infrastructure/caddy/Caddyfile`](infrastructure/caddy/Caddyfile) routes `/api/*` and `/health` to `backend:8000` and all other paths to `frontend:3000`, enforcing security headers (`X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `-Server`) and a `10MB` `request_body` cap.

### Local Loopback HTTP (Default)
- `PUBLIC_BIND=127.0.0.1`, `HTTP_PORT=8080`, `SITE_ADDRESS=:80`, `COOKIE_SECURE=false`
- Access at `http://127.0.0.1:8080`.
- `COOKIE_SECURE=false` is required on plain HTTP so browsers send the `jobpilot_session` and `csrf_token` cookies.

### Public Domain / Automated HTTPS (Production or Remote Instabox)
1. Point your DNS A/AAAA record to the host's public IP and open TCP ports `80` and `443`.
2. Update `.env`:

   ```dotenv
   PUBLIC_BIND=0.0.0.0
   HTTP_PORT=80
   HTTPS_PORT=443
   SITE_ADDRESS=career.example.com
   COOKIE_SECURE=true
   ```

3. Restart Caddy and Backend so the updated environment variables take effect:

   ```sh
   docker compose up -d caddy backend
   ```

Caddy automatically obtains and renews TLS certificates for `SITE_ADDRESS`, storing certificate state in the `caddydata` volume. Note that `backend/app/auth.py` defaults `COOKIE_SECURE` to `"true"` whenever the variable is unset.

---

## 4. Ollama Model Initialization

Ollama starts with `OLLAMA_NO_CLOUD=1` and persists weights in the `models` volume. Pull the default chat and 1024-dimensional embedding models after the containers are healthy:

```sh
docker compose exec ollama ollama pull qwen3:8b
docker compose exec ollama ollama pull bge-m3
docker compose exec ollama ollama list
```

Verify connectivity from the dashboard under **Settings -> Check Ollama models** (calls `GET /api/models`), or directly check:

```sh
curl -fsS http://127.0.0.1:8080/api/health
```

---

## 5. Persistence, Backups, and Restores

### Persistent Named Volumes (`docker-compose.yml`)
- `pgdata`: PostgreSQL 16 + `pgvector` data directory
- `redisdata`: Redis AOF (`--appendonly yes`) queue persistence
- `models`: Pulled Ollama model weights (`/root/.ollama`)
- `caddydata` / `caddyconfig`: TLS certificates and Caddy runtime state

### Backup (`scripts/backup.sh`)
Creates a verified custom-format `pg_dump` under `backups/` with `umask 077`:

```sh
sh scripts/backup.sh
```

The script runs `pg_dump -Fc`, validates the archive using `pg_restore --list`, and outputs `backups/jobpilot-XXXXXX.dump`.

### Restore (`scripts/restore.sh`)
Restores a dump into a **new, separate database** (`fresh_database_name`) so you can verify contents before cutting over (it rejects overwriting `jobpilot`, `postgres`, or `template*`):

```sh
sh scripts/restore.sh backups/jobpilot-XXXXXX.dump jobpilot_restore_check
```

---

## 6. Restart Persistence Verification

After a container restart (`docker compose restart`) or full stack recreate (`docker compose down && docker compose up -d`):
- `migrate` automatically runs `alembic upgrade head` before `backend`, `celery-worker`, and `celery-beat` start.
- Approved profile versions, jobs, matches, resumes, applications, audit logs, automation rules, and `pgvector` embeddings remain intact in `pgdata`.
- Ollama models remain cached in `models`.

---

## 7. Troubleshooting

| Symptom | Likely Cause | Resolution |
|---|---|---|
| `503` on `/api/models` or model warnings in matching | Ollama models not pulled yet or `ollama` container starting | Run `docker compose exec ollama ollama pull qwen3:8b` and `bge-m3`, then check `docker compose logs ollama`. |
| Sign-in succeeds (`200`), immediately followed by `401 Sign in required` | `COOKIE_SECURE=true` while accessing via plain `http://` | Set `COOKIE_SECURE=false` in `.env` for local HTTP, or access over HTTPS (`https://...`) with `COOKIE_SECURE=true`. |
| `422 Choose a 1024-dimensional embedding model` on `/api/memory/index` | Configured `ollama_embedding_model` produces vectors != 1024 dims | Pull and select `bge-m3` (1024 dimensions) in **Settings**, then run **Index profile**. |
| `503 The selected export engine is unavailable` on PDF download | Running backend outside Docker on Windows without Pango/HarfBuzz | Use Docker (`docker compose`) for PDF export, or download `docx` / `txt` formats locally. |
| `429 Too many login attempts` | 8 failed logins within 300 seconds (note: through Caddy, all clients share Caddy's bridge IP) | Wait 5 minutes (`Retry-After: 300`) or inspect `docker compose logs backend`. |

## Candidate low-resource setup (development branch)

For a CPU-only host, check free disk, RAM and swap before building. Use the override with the base Compose file. This config is not benchmarked or approved for production.

```sh
free -h
df -h .
python3 scripts/init_env.py  # only if .env does not already exist
docker compose -f docker-compose.yml -f docker-compose.low-resource.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.low-resource.yml up -d --build
docker compose exec ollama ollama pull qwen3:4b
docker compose exec ollama ollama pull bge-m3
docker compose ps
```

Select qwen3:4b in the UI if a saved model setting overrides the environment. Keep the default loopback bind for private testing; configure trusted HTTPS before remote access. Verify available disk before each model pull. No external applications should be submitted in development.

## One-command CPU setup

Run `bash setup.sh` from the repository root. The script installs missing Debian/Ubuntu dependencies where available, preserves existing credentials and named volumes, uses the CPU override, downloads the local models, and checks the stack. Existing UI settings may override model defaults. Remote access and external provider credentials require separate authorized configuration. Run the optional benchmark on the actual target host.

## Recover disk-limited CPU installation

After a failed build, run `bash setup.sh --recover-build-cache`. This explicitly removes unused Docker build cache (including unused cache from other builds) and, only if no existing containers use it, the old full `ollama/ollama:latest` image. No containers, named volumes, profile data or `.env` are deleted. The compact CPU image extracts the official Linux release without GPU runtime directories. Backend is built once with test-only Playwright/pytest dependencies excluded; CI still builds with tests enabled. The script checks both Docker and containerd storage and stops if model downloads do not fit. Actual target-host smoke testing is required.

## Trusted HTTPS proxy login

For a trusted HTTPS hosting proxy that changes the upstream Host header, set the exact externally visible origin using `python3 scripts/configure-origin.py`, then rebuild backend and recreate it with the original Compose configuration. This keeps CSRF tokens, cross-site rejection and secure cookies enabled; arbitrary forwarded headers are not trusted. Keep the bind private unless independently configuring trusted HTTPS. The browser must use the configured HTTPS origin. A local HTTP login will no longer work with secure cookies after this change.
