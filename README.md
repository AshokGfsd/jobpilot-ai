# JobPilot AI

Self-hosted, single-user career workspace built around **approved profile versions**, **explainable job matching**, **evidence-grounded resume tailoring**, **manual application confirmation**, and **local LLM interview coaching**.

> [!IMPORTANT]
> Updating your approved profile affects future matches and resumes while preserving the exact profile version and resume attached to existing applications. External automated application submission is **disabled by default** in development and production.

---

## Key Capabilities

| Area | Implemented Behavior |
|---|---|
| **Profile & Versioning** | Optimistic-locked `PUT /api/profile` (`base_version`), full version history, reviewed PDF/DOCX text extraction in an isolated parser subprocess (`requires_approval: true`), JSON export, and full account erase. |
| **Semantic Memory** | Versioned `pgvector` embeddings (`profile_embeddings` + HNSW cosine index) indexed via `POST /api/memory/index` and queried via `GET /api/memory`. Re-indexing is flagged (`index_required`) whenever profile version or embedding model changes. |
| **Job Discovery & Import** | Configurable public HTTPS board feeds for **Greenhouse**, **Lever**, and **Ashby** (`Authorized discovery only`), plus manual job entry and raw alert-email import for all other portals (`Manual application only`). |
| **Explainable Matching** | Weighted 7-factor scoring (`skills`, `experience`, `role`, `projects`, `location`, `education`, `salary`), explicit `unknown` vs `pass`/`fail` eligibility checks, optional local LLM skill extraction and semantic similarity, and cross-job skill gap roadmaps. |
| **Grounded Resume Studio** | Deterministic evidence-allowlisted resume drafts (`1` or `2` pages, 8 templates; `custom` honors `profile.data.resume_section_order`, configurable under Career preferences, falling back to `software-engineer` order when unset), line-level validation (`validate_resume`), cover letter drafts, and `TXT` / `DOCX` / `PDF` (WeasyPrint in container) exports. |
| **Applications & Confirmation** | Approval gate (`pending_approval` -> `manual_action_required`), manual confirmation requiring non-empty employer receipt (`applied` + `applied_at`), full status/event timeline, recruiter notes, and audit logging. |
| **Interview Preparation** | 5-category practice packs (`hr`, `technical`, `coding`, `project`, `managerial`) + study plan in English (`en`) or Tamil (`ta`), plus rubric-based answer scoring (`evaluate_practice`). |
| **Operations & Automation** | Persisted schedule rules and durable run queue (`Celery` + `Redis` + `PostgreSQL`) for `discovery`, `matching`, `resumes`, `interviews`, and notification-only `applications` (`manual_action_required`). |

---

## Technology Stack

- **Frontend:** Next.js 16 (App Router), React 19, TypeScript 5.9, Tailwind CSS 3, Lucide icons, Vitest, Playwright
- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL 16 (`pgvector`), Celery 5.7, Redis 7
- **Document Processing:** `pypdf`, `python-docx`, `defusedxml`, Jinja2, WeasyPrint (with Pango/HarfBuzz in Docker)
- **Local AI & Tools:** Ollama (`OLLAMA_NO_CLOUD=1`) orchestrated with LangGraph + stateless HTTP MCP server (`mcp_servers/server.py`)
- **Edge Proxy:** Caddy 2 (`infrastructure/caddy/Caddyfile`)

---

## Quickstart (Docker Compose)

1. **Generate local credentials** (creates `.env` with `0600` permissions without overwriting an existing file):

   ```sh
   python3 scripts/init_env.py
   ```

2. **Start the isolated stack**:

   ```sh
   docker compose up -d --build
   ```

   *(For NVIDIA GPU acceleration on the Ollama container, add `-f docker-compose.gpu.yml`:)*

   ```sh
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
   ```

3. **Pull the default local models into Ollama**:

   ```sh
   docker compose exec ollama ollama pull qwen3:8b
   docker compose exec ollama ollama pull bge-m3
   ```

4. **Sign in**:
   - Read the generated `JOBPILOT_PASSWORD` from `.env`.
   - Open `http://127.0.0.1:8080` in your browser and sign in.

---

## Model Sizing Guidance

Defaults configured in [`.env.example`](.env.example), [`backend/app/services.py`](backend/app/services.py), and [`backend/app/model_client.py`](backend/app/model_client.py) use `qwen3:8b` and `bge-m3` (`OLLAMA_CONTEXT_LENGTH=8192`). Semantic memory (`backend/app/memory.py`) requires a **1024-dimensional** embedding model such as `bge-m3`.

| Role | Model | Typical Footprint | Notes |
|---|---|---|---|
| **Chat / Reasoning (Lightweight)** | `qwen3:4b` | ~3–4 GB RAM / VRAM | Fastest local response for laptops/CPU-only setups; less consistent JSON formatting on long descriptions. |
| **Chat / Reasoning (Default)** | `qwen3:8b` | ~6–8 GB RAM / VRAM | Default balanced choice for structured skill extraction, interview packs, and practice review. |
| **Chat / Reasoning (Higher Quality)** | `qwen3:14b` | ~10–12 GB RAM / VRAM | Stronger Tamil/English coaching nuances and complex rubric scoring (recommended with GPU). |
| **Chat / Reasoning (Large Workstation)** | `qwen3:32b` | ~20–24 GB VRAM / RAM | Highest local quality; requires workstation/server GPU memory. |
| **Embeddings (Required 1024-dim)** | `bge-m3` | ~1.2–2 GB RAM / VRAM | Default multilingual (English + Tamil) 1024-dim embedding model validated by `POST /api/memory/index`. |

> [!NOTE]
> Cloud-hosted Ollama tags ending in `-cloud` or `:cloud` are explicitly blocked by `backend/app/model_client.py`, and the Ollama container sets `OLLAMA_NO_CLOUD=1`.

---

## Core Acceptance Workflow

1. **Profile Approval:** Upload a PDF/DOCX for review (`POST /api/profile/import`) or fill the profile form, then approve version 1 (`PUT /api/profile` with `base_version: 0`). Optionally index it for semantic search (`POST /api/memory/index`).
2. **Job Import / Discovery:** Configure a public Greenhouse, Lever, or Ashby board slug (`PUT /api/providers/{name}` + `POST /api/providers/{name}/sync`), submit the manual job form (`POST /api/jobs`), or paste an alert email (`POST /api/jobs/email`).
3. **Explainable Match:** Score a job (`POST /api/jobs/{job_id}/match`) against the latest approved profile version. Review component weights, missing skills, and eligibility checks.
4. **Resume Studio:** Generate a tailored resume (`POST /api/jobs/{job_id}/resumes`), edit only with approved profile claims (`PATCH /api/resumes/{resume_id}`), approve it (`{"approved": true}`), and download `txt`, `docx`, or `pdf`.
5. **Application & Tracking:** Prepare an application packet (`POST /api/jobs/{job_id}/applications`), approve it (`POST /api/applications/{id}/approve`), submit manually on the employer's site, and record confirmation evidence (`PATCH /api/applications/{id}` with `status: "applied"` and non-empty `evidence`).
6. **Interview Practice:** Generate category-complete practice questions (`POST /api/applications/{id}/interview`) tied to the submitted resume and current profile, and submit practice answers for rubric feedback (`POST /api/applications/{id}/practice`).

---

## Verification & Test Commands

### Backend Tests (Python 3.12)

From the repository root (PowerShell example matching Windows `.venv`):

```powershell
$env:PYTHONPATH = "c:\work\jobpilot-ai\backend;c:\work\jobpilot-ai"
c:\work\jobpilot-ai\.venv\Scripts\python.exe -m pytest backend/tests -v
```

On Linux / inside the backend container:

```sh
PYTHONPATH=/srv pytest tests -v
```

To run the PostgreSQL + `pgvector` Alembic migration and HNSW cosine similarity test (`backend/tests/test_postgres_migrations.py`):

```sh
TEST_POSTGRES_URL="postgresql+psycopg://jobpilot:<password>@localhost:5432/jobpilot_test" pytest backend/tests/test_postgres_migrations.py -v
```

### Frontend Checks

From `frontend/`:

```sh
npm run typecheck
npm test
npm run build
```

---

## Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) — System topology, LangGraph `CareerState`, MCP server, PostgreSQL/`pgvector` schema, Celery queue, and trust boundaries.
- [DEPLOYMENT.md](DEPLOYMENT.md) — Local vs Linux/Instabox setup, `.env` generation, CPU/GPU Compose, Caddy HTTPS, Ollama initialization, backups, restores, and troubleshooting.
- [API_DOCUMENTATION.md](API_DOCUMENTATION.md) — Complete reference for all `/api/*` and `/health` endpoints, schemas, CSRF rules, and error status codes.
- [PROVIDER_CAPABILITIES.md](PROVIDER_CAPABILITIES.md) — Exact portal classification (`Greenhouse`/`Lever`/`Ashby` feeds vs 11 manual-only portals), validation limits, and mock-only automated submission contract.
- [SECURITY.md](SECURITY.md) — Threat model, auth/CSRF/rate-limit controls, isolated parser sandbox, SSRF/prompt-injection defenses, and proxy rate-limit considerations.
- [`demo/`](demo/) — Synthetic sample fixtures (`sample_profile.json`, `sample_job.json`, `greenhouse_fixture.json`, `sample_alert_email.txt`) safe for local testing.
