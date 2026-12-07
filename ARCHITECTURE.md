# Architecture

JobPilot AI isolates public web exposure, database state, untrusted document parsing, local LLM inference, and external board discovery behind explicit service boundaries.

---

## System Topology

```mermaid
flowchart TD
    Browser["Browser (Same-Origin UI + Cookies)"] --> Caddy["Caddy Edge Proxy (Only Published Ports 8080/8443)"]
    Caddy -->|"/api/*, /health"| Backend["FastAPI Backend (:8000)"]
    Caddy -->|"All UI Routes"| Frontend["Next.js Frontend (:3000)"]

    Backend -->|"SQLAlchemy / psycopg"| Postgres["PostgreSQL 16 + pgvector (:5432)"]
    Backend -->|"Isolated subprocess python -I"| DocWorker["document_worker.py (PDF/DOCX Sandbox)"]
    Backend -->|"HTTP /api/tags, /api/chat, /api/embed"| Ollama["Ollama Local Models (:11434, OLLAMA_NO_CLOUD=1)"]
    Backend -->|"Streamable HTTP + Bearer MCP_TOKEN"| MCP["MCP Server (mcp_servers/server.py :8001)"]
    MCP -->|"Fixed HTTPS APIs (Greenhouse/Lever/Ashby)"| Feeds["Public Job Board Feeds"]
    MCP -->|"HTTP /api/chat"| Ollama

    Beat["Celery Beat (30s tick)"] -->|"Enqueue task"| Redis["Redis 7 Broker (:6379)"]
    Redis -->|"jobpilot.tick / jobpilot.advance"| Worker["Celery Worker (--concurrency=1)"]
    Worker --> Postgres
    Worker --> Ollama
    Worker -->|"Optional MCP_URL discovery"| MCP
```

> [!NOTE]
> `mcp-server` receives **no database credentials** (`DATABASE_URL` is omitted from its container environment). It operates strictly on caller-supplied `Snapshot` and `Board` payloads.

---

## FastAPI Backend (`backend/app/`)

[`backend/app/main.py`](backend/app/main.py) mounts six routers under `/api` plus unprefixed `/health` and `/api/health`:

| Router Module | Responsibility |
|---|---|
| [`auth.py`](backend/app/auth.py) | Argon2id password verification, HS256 JWT (`jobpilot_session`), double-submit `csrf_token` + `X-CSRF-Token`, `Origin`/`Sec-Fetch-Site` validation, `session_version` revocation, and per-IP login rate limiting. |
| [`career_api.py`](backend/app/career_api.py) | Profile versioning, document import, GDPR-style export/erase, manual & email job import, matching, resume generation/editing/download, skill roadmap, `/api/models`, `/api/settings`, `/api/notifications`, `/api/activity`, `/api/overview`. |
| [`application_api.py`](backend/app/application_api.py) | Application packet preparation, owner approval (`approve`), manual confirmation & tracking state transitions (`manual_transition`), interview generation, and practice evaluation. |
| [`providers.py`](backend/app/providers.py) | Public board feed configuration (`Greenhouse`, `Lever`, `Ashby`), manual-only portal listing, board synchronization (`fetch_board`, `sync`), and error state persistence. |
| [`memory.py`](backend/app/memory.py) | Semantic memory chunking, 1024-dimensional embedding validation, `MemoryIndex` freshness tracking, and `pgvector` cosine similarity search. |
| [`automation.py`](backend/app/automation.py) | Schedule `Rules` validation, durable `AutomationRun` queuing, start/pause/stop/emergency-stop controls, cancellation of queued/running runs, and failure retry guards. |

### Middleware & Error Contracts
- **`BodyLimit` (`main.py`):** Caps incoming request bodies at `1 MiB` (`6 MiB` for `/api/profile/import`).
- **Response Headers (`main.py`):** Attaches `Cache-Control: no-store` and `X-Content-Type-Options: nosniff` to every HTTP response.
- **Safe Structured Logging (`main.py`):** Logs JSON `{event, route, method, status, duration_ms}` using the matched route template only (never raw URL IDs, query strings, or user payloads).
- **Transaction Boundary (`services.py`):** Service helpers (`save_profile`, `import_job`, `store_match`, `store_resume`, `app_event`) flush changes; API endpoints and worker phases own `commit()` / `rollback()`.

---

## LangGraph Intelligence Workflow (`backend/app/intelligence.py`)

Synchronous, database-independent workflows are compiled into a LangGraph `StateGraph(CareerState)` in [`backend/app/intelligence.py`](backend/app/intelligence.py).

```mermaid
flowchart LR
    Start((START)) --> Profile["profile_agent (_check_profile)"]
    Profile -->|"action == 'match'"| Match["matching_agent (_matching_node)"]
    Profile -->|"action == 'resume'"| Resume["resume_agent (_resume_node)"]
    Profile -->|"action == 'interview'"| Interview["interview_agent (_interview_node)"]
    Profile -->|"action == 'practice'"| Practice["practice_agent (_practice_node)"]
    Resume --> Validate["validation_agent (_validate_node)"]
    Match --> End((END))
    Validate --> End
    Interview --> End
    Practice --> End
```

### Node Responsibilities & Grounding Rules
- **`profile_agent`:** Ensures `profile` is a dict for `match`, `resume`, and `interview` actions.
- **`matching_agent` (`matching.py`):** Computes deterministic 7-factor weighted scores; optionally calls Ollama structured extraction (`Requirements`) and embeddings (`embed_texts`) when `use_models=True`, recording non-fatal outages in `warnings` instead of failing.
- **`resume_agent` + `validation_agent` (`resume.py`):** Selects ranked evidence from `profile_evidence(profile)` within page character budgets (`pages * 2350`), renders cover letters, and runs `validate_resume(profile, text)` so ungrounded claims raise `ValueError` before persistence.
- **`interview_agent` (`interview.py`):** Builds `submitted/*` refs from the resume attached to the application alongside top job-matched profile evidence, requests `InterviewPack` covering all 5 required categories (`hr`, `technical`, `coding`, `project`, `managerial`), and rejects any returned `evidence_refs` outside supplied references.
- **`practice_agent` (`interview.py`):** Evaluates candidate answers against the rubric (`PracticeReview`) in English or Tamil (`en`/`ta`), validating strict integer scores `0..100`.

---

## MCP Stateless HTTP Server (`mcp_servers/server.py`)

`mcp_servers/server.py` exposes 35 tools via `FastMCP("JobPilot", stateless_http=True, json_response=True)` mounted at `/mcp`:

- **Transport & Auth:** Wrapped in an ASGI gate requiring `Authorization: Bearer <MCP_TOKEN>` (`len(MCP_TOKEN) >= 32`, constant-time `hmac.compare_digest`). `TransportSecuritySettings` restricts `allowed_hosts` to `["mcp-server:8001", "127.0.0.1:*", "localhost:*"]` with `allowed_origins=[]`.
- **Tool Groups:**
  - *Profile Snapshot (allowlisted read-only):* `get_profile`, `get_profile_version`, `search_profile_memory`, `validate_profile_claim`, `get_skills`, `get_projects`, `get_work_experience`
  - *Board Discovery & Normalization:* `search_jobs`, `normalize_job`, `get_job_details`, `check_job_status`, `detect_duplicate_job`, `get_company_information`
  - *Resume & Export:* `generate_resume`, `validate_resume`, `calculate_keyword_coverage`, `generate_cover_letter`, `export_resume_pdf`, `export_resume_docx`
  - *Applications (Manual-by-Default):* `check_provider_capabilities`, `prepare_application`, `get_screening_questions`, `prepare_screening_answers`, `request_application_approval`, `submit_authorized_application` (returns `manual_action_required`), `verify_application_submission` (returns `submission_unverified`), `open_application_page` (returns `permission: "manual_navigation"`)
  - *Interview Coaching:* `generate_hr_questions`, `generate_technical_questions`, `generate_coding_questions`, `generate_project_questions`, `generate_managerial_questions`, `generate_sample_answers`, `generate_interview_study_plan`, `evaluate_practice_answer`
- **Backend Client (`backend/app/mcp_client.py`):** When `MCP_URL` is configured, `providers.sync` routes discovery through `mcp_client.discover(provider, board)` -> `search_jobs`.

---

## PostgreSQL + `pgvector` Data Model & Versioning Invariants

Schema migrations live in [`backend/migrations/versions/0001_core.py`](backend/migrations/versions/0001_core.py) and [`0002_operations.py`](backend/migrations/versions/0002_operations.py):

- **Core Tables (`0001`):** `users`, `profiles`, `profile_versions`, normalized child records (`skills`, `experiences`, `education`, `projects`, `certifications`, `preferences`), `profile_documents`, `profile_embeddings` (`VECTOR(1024)`), `companies`, `jobs` (unique `(user_id, fingerprint)` and `(user_id, url)`), `job_matches` (unique `(job_id, profile_version_id)`), `generated_resumes`, `applications` (unique `(user_id, job_id)`), `application_events`, `interview_answers`, `settings`, `notifications`, `audit_logs`.
- **Operations & Vector Index (`0002`):** `job_providers`, `automation_rules`, `automation_runs`, `job_embeddings`, `memory_indexes`, and PostgreSQL HNSW index `ix_profile_embeddings_cosine` (`USING hnsw (embedding vector_cosine_ops)`).

### Versioning Invariants
1. **Immutable Profile Versions:** `PUT /api/profile` locks the user row, checks `current.version == body.base_version` (`409` on stale writes), and creates an immutable `ProfileVersion` row.
2. **Application Snapshot Integrity:** `Resume` stores `profile_version_id` and `job_id`. Once attached to an `Application`, `PATCH /api/resumes/{id}` is blocked (`409`), and `Application.snapshot` freezes match metrics and approved screening answers at preparation time.
3. **Versioned Semantic Memory:** `MemoryIndex` binds `(version_id, model)`. Any profile update or embedding model change causes `GET /api/memory` to return `status: "index_required"` until `POST /api/memory/index` rebuilds embeddings for the latest `ProfileVersion`.

---

## Celery + Redis Durable Queue (`backend/app/worker.py`)

PostgreSQL (`automation_rules`, `automation_runs`) is the source of truth; Redis carries wake-up signals only.

1. **`jobpilot.tick` (every 30s via Beat):**
   - Marks `"running"` runs older than 30 minutes as `"failed"` (`with_for_update(skip_locked=True)`) and creates an `automation_failed` notification.
   - Finds due `"running"` rules (`next_run <= now`); if inside `[start_hour, end_hour)` in `cfg.timezone`, queues each configured action idempotently and sets `next_run = now + interval_hours`, else defers `next_run` by 5 minutes.
   - Calls `advance.delay(uid)` (with **no** submission adapter).
2. **`jobpilot.advance(uid, submission_adapter=None)`:**
   - Claims the oldest `"queued"` run for `uid` when no other run for `uid` is `"running"`.
   - Processes each key in its own transaction, checking cancellation (`run.status != "running"`) and `pause` (`rule.state == "paused"` -> resets run to `"queued"`) at every job boundary.
   - For `"discovery"` errors, persists `Provider.error` in the recovery transaction.
   - For `"interviews"`, uses `settings["language"]`, stores `{**result, "profile_version": profile.version, "resume_id": resume.id}`, and writes `audit(db, uid, "interview.generated", application.id)`.
   - For `"applications"` with `submission_adapter=None` (default in dev and prod), never submits externally: completes the run with `"Manual action required. No provider is authorized to submit applications."` and creates a `manual_action_required` notification.
   - Only when a `SubmissionAdapter` is explicitly injected in tests does `_submit_one` execute the two-phase automatic submission pipeline (checking 7 gates, duplicate guard, and timezone daily limit, committing `"submitting"` before calling `submit()`, then updating to `"applied"`, `"submission_unverified"`, or `"failed"`).

---

## Trust Boundaries

- **Untrusted Inputs:** Uploaded resumes, job descriptions, provider payloads, and pasted emails are treated strictly as untrusted data (`HTMLParser` unescaping, `defusedxml`, isolated `python -I` subprocess, JSON-framed user messages to Ollama).
- **Private Data Isolation:** `preferences` (such as `current_salary`) and `screening_answers` are excluded from `SECTIONS` / `profile_evidence`, resume generation, and MCP memory/interview payloads.
- **No Raw URL Fetching:** External job feeds use static HTTPS templates plus validated `SLUG` identifiers; redirects (`3xx`) are explicitly rejected.
