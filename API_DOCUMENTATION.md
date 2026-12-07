# API Documentation

All application routes are mounted under `/api` in [`backend/app/main.py`](backend/app/main.py) (with OpenAPI UI at `/api/docs` and `/api/openapi.json`; ReDoc disabled).

---

## Global Conventions

### Authentication & CSRF
- **Session Cookie:** `jobpilot_session` (`HttpOnly`, `SameSite=Strict`, TTL `8 hours`, signed HS256 JWT with `aud: "jobpilot-api"` and server-checked `session_version`).
- **CSRF Cookie & Header:** Login also sets `csrf_token` (`HttpOnly=False`, `SameSite=Strict`). All authenticated `POST`, `PUT`, `PATCH`, and `DELETE` requests MUST pass `X-CSRF-Token: <csrf_token>` and satisfy same-origin checks (`Origin` matches `Host`, `Sec-Fetch-Site != "cross-site"`).
- **Request Size Caps (`BodyLimit`):** `1 MiB` for standard requests; `6 MiB` for `POST /api/profile/import`. Larger bodies return `413`.
- **Input Rules (`schemas.Input`):** Extra unknown fields are forbidden (`extra="forbid"`), strings are whitespace-stripped, and `NaN`/`Inf` numbers are rejected (`422`).

### Standard Error Status Codes

| Code | Meaning |
|---|---|
| `400` | Provider configuration or board sync error (`providers.py`). |
| `401` | Missing/invalid/expired session cookie or bad login credentials. |
| `403` | Invalid/missing `X-CSRF-Token`, mismatched `Origin`, or `Sec-Fetch-Site: cross-site`. |
| `404` | Owned record or unknown action/version not found. |
| `409` | Concurrency/state conflict (stale `base_version`, missing approved profile/resume, editing resume bound to application, invalid application transition, automation paused/stopped, or `IntegrityError`). |
| `413` | Request body exceeds `BodyLimit` (`1 MiB` / `6 MiB`) or uploaded file exceeds `5 MiB`. |
| `422` | Pydantic validation failure, unsupported resume claim, missing application confirmation evidence, invalid embedding dimension, or `ValueError`. |
| `429` | Login rate limit exceeded (`8` attempts per `300s`, returns `Retry-After: 300`). |
| `503` | `IntelligenceUnavailable` (Ollama unreachable/invalid response or PDF export native library missing), missing `JWT_SECRET`/`JOBPILOT_PASSWORD`, or `SQLAlchemyError`. |

---

## 1. Health (`main.py`)

| Method | Path | Auth / CSRF | Description & Response | Errors |
|---|---|---|---|---|
| `GET` | `/health` | None | Executes `SELECT 1`; returns `{"status": "ok"}`. | `503` |
| `GET` | `/api/health` | None | Same health check mounted under `/api`. | `503` |

---

## 2. Authentication (`auth.py`)

| Method | Path | Auth / CSRF | Request Body | Response | Errors |
|---|---|---|---|---|---|
| `POST` | `/api/auth/login` | Same-Origin only (no session/CSRF required) | `{"password": str}` (`1..1024` chars) | Sets `jobpilot_session` + `csrf_token` cookies; returns `{"id": int, "name": "Owner"}`. | `401`, `403`, `422`, `429`, `503` |
| `GET` | `/api/auth/me` | Session | — | `{"id": int, "name": str}` | `401`, `503` |
| `POST` | `/api/auth/logout` | Session + CSRF | — | Increments `session_version`, clears cookies; returns `{"ok": true}`. | `401`, `403`, `503` |

---

## 3. Profile & Documents (`career_api.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `GET` | `/api/profile` | Session | — | `{"version": int, "data": dict}` (`version: 0, data: {}` if unapproved) | `401` |
| `PUT` | `/api/profile` | Session + CSRF | `ProfileInput`: `{"base_version": int >= 0, "data": dict}` (`data.name` non-empty string; `name`/`email`/`summary`/`location` strings; `skills`/`projects`/`experience`/`education` lists `<= 500`; total serialized size `<= 150,000` chars) | Creates next immutable `ProfileVersion`; returns `{"version": int, "data": dict}`. | `401`, `403`, `409`, `422` |
| `GET` | `/api/profile/versions` | Session | — | `[{"version": int, "created_at": datetime}, ...]` (newest first) | `401` |
| `GET` | `/api/profile/versions/{version}` | Session | Path `version: int` | `{"version": int, "data": dict, "created_at": datetime}` | `401`, `404` |
| `POST` | `/api/profile/import` | Session + CSRF | `multipart/form-data` `file` (`.pdf` or `.docx`, `<= 5 MiB`) | Isolated parser output `{"text": str, "profile": dict, "suggested_profile": dict, "requires_approval": true, "filename": str, "document_id": int}` | `401`, `403`, `413`, `422` |
| `GET` | `/api/profile/export` | Session | — | Full JSON bundle: `{"versions": [...], "documents": [...], "jobs": [...], "resumes": [...], "applications": [...], "settings": dict}` | `401` |
| `DELETE` | `/api/profile` | Session + CSRF | `{"confirm": "DELETE"}` | Cascades user data deletion, clears cookies; returns `{"deleted": true}`. | `401`, `403`, `422` |

---

## 4. Jobs, Matching & Skill Gaps (`career_api.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `GET` | `/api/jobs` | Session | — | List of jobs (`job_json` with latest profile `match` or `null`) | `401` |
| `POST` | `/api/jobs` | Session + CSRF | `JobInput`: `title` (`1..300`), `company` (`1..300`), `description` (`1..150,000`), optional `url` (`https`, no creds/whitespace/backslash, `<= 2048`), `location` (`<= 300`), `skills` (`<= 300`), `details` (`dict`) | Deduplicated `job_json` (idempotent on `fingerprint` or `url`) | `401`, `403`, `422` |
| `POST` | `/api/jobs/email` | Session + CSRF | `{"raw_email": str}` (`1..200,000` chars; must have `Subject` header and `text/plain` body) | Imported `job_json` with `source: "email"`, `company: "Unspecified employer"` | `401`, `403`, `422` |
| `GET` | `/api/jobs/{job_id}` | Session | Path `job_id: int` | `job_json` | `401`, `404` |
| `POST` | `/api/jobs/{job_id}/match` | Session + CSRF | Path `job_id: int` | `JobMatch.data`: `score`, `label`, `matched_skills`, `missing_skills`, `components`, `explanation`, `eligibility`, `evidence_coverage`, `signals`, `warnings`, `metrics`, `profile_version` | `401`, `403`, `404`, `409`, `422` |
| `POST` | `/api/jobs/{job_id}/resumes` | Session + CSRF | `{"template": str = "software-engineer", "pages": 1 \| 2 = 2}` (`template` must be in `TEMPLATES`) | Generated `resume_json` (`approved: false`) | `401`, `403`, `404`, `409`, `422` |
| `GET` | `/api/skill-gaps` | Session | — | `{"roadmap": [{"skill": str, "jobs": int, "priority": int, "project": str}, ...]}` aggregated across latest profile matches | `401` |

---

## 5. Resumes (`career_api.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `GET` | `/api/resumes` | Session | — | List of `resume_json` (newest first) | `401` |
| `GET` | `/api/resumes/{resume_id}` | Session | Path `resume_id: int` | `resume_json` | `401`, `404` |
| `PATCH` | `/api/resumes/{resume_id}` | Session + CSRF | `{"text": str \| null, "approved": bool \| null}` (`text` `1..50,000`) | Re-validates against stored `ProfileVersion`. Only when `text` is supplied and differs from stored text does it rebuild `sections` across `set(SECTIONS)`, rebuild `evidence` from all matching `(section, text)` pairs in `profile_evidence(profile.data)`, update `validation`, clear `keyword_coverage: null`, and reset `approved: false` (before applying `approved` if provided). Approving without text edits preserves `keyword_coverage`. Blocked (`409`) once attached to an application. Returns `resume_json`. | `401`, `403`, `404`, `409`, `422` |
| `GET` | `/api/resumes/{resume_id}/download` | Session | Query `format`: `"txt" \| "docx" \| "pdf"` (default `"pdf"`) | Binary attachment (`Content-Disposition: attachment; filename="resume-{id}.{format}"`) | `401`, `404`, `422`, `503` |

---

## 6. Applications & Interview Practice (`application_api.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `POST` | `/api/jobs/{job_id}/applications` | Session + CSRF | `{"resume_id": int > 0}` | Requires approved `Resume` for `(job_id, latest_profile.id)`. Creates packet (`pending_approval`, or `manual_action_required` if `application_mode == "manual"`); idempotent for same `resume_id`. Returns `application_json`. | `401`, `403`, `404`, `409`, `422` |
| `GET` | `/api/applications` | Session | — | List of summary `application_json` (`detail=False`) | `401` |
| `GET` | `/api/applications/{application_id}` | Session | Path `application_id: int` | Full `application_json` (includes `resume`, `cover_letter`, `screening_answers`, `interview`, `events`, `attempts`) | `401`, `404` |
| `POST` | `/api/applications/{application_id}/approve` | Session + CSRF | Path `application_id: int` | Idempotent when already `manual_action_required`; otherwise requires `pending_approval` (`409`) and transitions `pending_approval` -> `approved` -> `manual_action_required`. Returns `application_json`. | `401`, `403`, `404`, `409` |
| `PATCH` | `/api/applications/{application_id}` | Session + CSRF | `{"status": str?, "notes": str?, "evidence": str?, "recruiter": str?}` | Updates details and/or applies `manual_transition` (see transition rules below). Retaining non-empty `evidence` is enforced once `applied_at` is set (`422`). Returns `application_json`. | `401`, `403`, `404`, `409`, `422` |
| `GET` | `/api/applications/{application_id}/interview` | Session | Path `application_id: int` | Stored `application.interview` dict (`{}` if not generated yet) | `401`, `404` |
| `POST` | `/api/applications/{application_id}/interview` | Session + CSRF | `{"language": "en" \| "ta" = "en"}` | Generates 5-category practice set + `study_plan`, persists `profile_version` & `resume_id`, records `interview.generated` audit log; returns `interview`. | `401`, `403`, `404`, `409`, `422`, `503` |
| `POST` | `/api/applications/{application_id}/practice` | Session + CSRF | `{"question_index": int >= 0, "answer": str (1..8000), "language": "en" \| "ta" = "en"}` | Evaluates answer via local model, stores `InterviewAnswer`; returns evaluation (`score`, `correctness`, `clarity`, `relevance`, `completeness`, `feedback`, `improved_answer`, `language_observations`, `next_steps`, `metrics`, `label`). | `401`, `403`, `404`, `422`, `503` |

### Application Status Transitions (`manual_transition`)
- **Terminal states (`withdrawn`, `accepted`, `rejected`):** Closed; further status transitions return `409`.
- **Withdrawal (`withdrawn`):** Allowed from any non-terminal state (including `pending_approval`).
- **Pre-submission (`manual_action_required`, `submission_unverified`, `submitting`, `failed`):** Can transition among `manual_action_required`, `submission_unverified`, and `failed`, or to `applied` (requires non-empty `evidence`, otherwise `422`; sets `applied_at`). Direct `pending_approval` -> `applied` is rejected (`409`); call `/approve` first.
- **Post-submission (`applied`, `recruiter_contacted`, `interview_scheduled`, `interview_completed`, `assessment`, `offer_received`):** Can transition to `recruiter_contacted`, `interview_scheduled`, `interview_completed`, `assessment`, `rejected`, `offer_received`, or `accepted` — with `accepted` permitted only from `offer_received` (`409` otherwise).

---

## 7. Models, Settings, Notifications, Activity & Overview (`career_api.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `GET` | `/api/models` | Session | — | `{"models": list[str], "ollama_model": str, "ollama_embedding_model": str}` | `401`, `503` |
| `GET` | `/api/settings` | Session | — | Merged defaults + user `Setting.data` (`ollama_model`, `ollama_embedding_model`, `scoring_weights`, `use_models`, `minimum_score`, `daily_limit`, `application_mode`, `language`) | `401` |
| `PATCH` | `/api/settings` | Session + CSRF | Partial `SettingsPatch` (`extra="forbid"`): `ollama_model` / `ollama_embedding_model` (regex `^[a-zA-Z0-9][a-zA-Z0-9.:/_-]{0,126}$`, rejecting `-cloud` / `:cloud` suffixes with `422`), `scoring_weights` (exact 7 non-negative `int` keys totaling `100`), `use_models` (`bool`), `minimum_score` (`0..100`), `daily_limit` (`0..100`), `application_mode` (`manual`\|`approval`\|`automatic`), `language` (`en`\|`ta`) | Updated settings object | `401`, `403`, `422` |
| `GET` | `/api/notifications` | Session | — | `[{"id": int, "kind": str, "message": str, "is_read": bool, "created_at": datetime}, ...]` | `401` |
| `POST` | `/api/notifications/{notification_id}/read` | Session + CSRF | Path `notification_id: int` | `{"is_read": true}` | `401`, `403`, `404` |
| `GET` | `/api/activity` | Session | — | Up to 200 latest `AuditLog` rows (`id`, `action`, `entity_id`, `created_at`) | `401` |
| `GET` | `/api/overview` | Session | — | `{"discovered", "strong_matches", "resumes", "pending", "total", "interviews", "rejections", "offers", "conversion"}` | `401` |

---

## 8. Job Providers (`providers.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `GET` | `/api/providers` | Session | — | List of all 14 providers (`Greenhouse`, `Lever`, `Ashby` + 11 manual portals) with `capability`, `supports_feed`, `board`, `last_sync`, `error` | `401` |
| `PUT` | `/api/providers/{name}` | Session + CSRF | Path `name`; Body `{"board": str}` matching `^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$` | `{"board": str}` (`400` if `name` is a manual-only portal) | `400`, `401`, `403`, `422` |
| `POST` | `/api/providers/{name}/sync` | Session + CSRF | Path `name` | Imports published jobs from configured feed (or via `MCP_URL`); returns `{"processed": int}`. On failure persists `Provider.error` and returns `400`. | `400`, `401`, `403` |

---

## 9. Semantic Memory (`memory.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `POST` | `/api/memory/index` | Session + CSRF | — | Chunks latest approved profile, validates 1024-dim embeddings, updates `MemoryIndex` + `ProfileEmbedding`; returns `{"count": int, "profile_version": int}`. | `401`, `403`, `409`, `422`, `503` |
| `GET` | `/api/memory` | Session | Query `q: str` (`max_length=2000`, default `""`) | `{"profile_version": int \| null, "items": [{"text": str, "score": float \| null}], "status": "ready" \| "index_required"}` | `401`, `422`, `503` |

---

## 10. Automation (`automation.py`)

| Method | Path | Auth / CSRF | Request Body / Params | Response | Errors |
|---|---|---|---|---|---|
| `GET` | `/api/automation` | Session | — | `{"state": str, "rules": Rules, "next_run": datetime \| null, "runs": list}` (last 100 runs) | `401` |
| `PUT` | `/api/automation/rules` | Session + CSRF | `Rules` (`extra="forbid"`): `interval_hours` (`1..168`, default `6`), `providers` (`<= 3`, configured feeds only, deduplicated), `minimum_score` (`0..100`, default `85`), `daily_limit` (`0..100`, default `5`), `mode` (`approval`\|`manual`\|`automatic`, default `approval`), `timezone` (valid IANA, default `UTC`), `start_hour` (`0..23`, default `0`) `<` `end_hour` (`1..24`, default `24`), `actions` (`<= 5` from `discovery`/`matching`/`resumes`/`interviews`/`applications`, default `["discovery", "matching"]`), `company_blacklist` / `title_blacklist` / `preferred_roles` / `preferred_locations` (`<= 100` each), `resume_template` (`<= 100`, validated against `TEMPLATES`, default `"software-engineer"`) | Saved `Rules` dict | `401`, `403`, `422` |
| `POST` | `/api/automation/retry/{run_id}` | Session + CSRF | Path `run_id: int` | Re-queues a `"failed"` non-`"applications"` run when not `"paused"` or `"emergency-stop"`; returns `{"id": int}`. | `401`, `403`, `404`, `409` |
| `POST` | `/api/automation/{action}` | Session + CSRF | Path `action`: controls (`start`, `pause`, `stop`, `emergency-stop`) or workflows (`discovery`, `matching`, `resumes`, `interviews`, `applications`) | Control returns `{"state": str}` (`start` sets `next_run`; `pause`/`stop`/`emergency-stop` clear `next_run: null`; `stop`/`emergency-stop` cancel `queued`/`running` runs). Workflow returns `{"id": int, "status": str}` (idempotent when queued/running; `409` `"Resume or start automation before requesting a run"` when `paused` or `emergency-stop`). | `401`, `403`, `404`, `409` |
