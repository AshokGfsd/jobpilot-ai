# Provider Capabilities & Submission Boundaries

JobPilot AI separates **public board feed discovery** from **manual portal tracking** and strictly disables external employer application submission by default.

---

## Portal Classification (`backend/app/providers.py`)

### 1. Configurable Public Discovery Feeds (`FEEDS`)

| Provider | Capability Label | Public API Endpoint Template | Notes |
|---|---|---|---|
| **Greenhouse** | `Authorized discovery only` (once configured) / `Not configured` | `https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` | Reads `jobs` array (`title`, `content`, `absolute_url`, `location.name`, optional `companyName`). |
| **Lever** | `Authorized discovery only` / `Not configured` | `https://api.lever.co/v0/postings/{board}?mode=json&limit=100&skip={offset}` | Paginates 100 postings per request (`offset` `0..900`); reads `text`, `descriptionPlain` (falling back to `description` / `descriptionHtml`), `hostedUrl`, `categories.location`. |
| **Ashby** | `Authorized discovery only` / `Not configured` | `https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true` | Skips entries with `isListed: false`; reads `title`, `descriptionPlain` (falling back to `descriptionHtml` / `description`), `jobUrl`, `location`. |

### 2. Manual Application Only Portals (`MANUAL`)

All 11 portals below are explicitly marked **`Manual application only`** (`supports_feed: false`). Calling `PUT /api/providers/{name}` on any of them returns HTTP `400` (`"This provider supports manual import"`):

1. **LinkedIn**
2. **Indeed**
3. **Naukri**
4. **Foundit**
5. **Instahyre**
6. **Cutshort**
7. **Wellfound**
8. **Hirist**
9. **Internshala**
10. **Glassdoor**
11. **Company careers**

---

## Feed Validation & Normalization Guardrails (`providers.py`)

- **No Arbitrary URLs:** Only the three fixed HTTPS endpoint templates above can be fetched. Users configure only the **board identifier slug**, never a custom URL.
- **Slug Validation (`SLUG`):** Must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$` in `BoardConfig`, `fetch_board`, and MCP `Board`.
- **Redirect Blocking:** `httpx.Client` runs with `follow_redirects=False` and `trust_env=False`, and `fetch_board` explicitly raises `ValueError("Redirects are not permitted")` on any `300 <= status_code < 400` response.
- **Size & Item Caps:** `MAX_BYTES = 8 MiB` per feed HTTP response; processes up to `1000` postings per page.
- **Field Sanitization:**
  - HTML tags are stripped via `HTMLParser` + `html.unescape` and descriptions are capped at `30,000` characters (`plain(body)`).
  - Normalized `title`, `company`, and `location` are trimmed and truncated to `300` characters (`JobInput` max length).
  - Posting URLs must be valid `https://` URLs with a hostname, `<= 2048` characters, and no embedded credentials, whitespace, control characters, or backslashes.
- **Deduplication:** `import_job` deduplicates per user by `SHA-256(company + title + location + description)` fingerprint or matching non-null `url`.
- **Error Persistence:** Sync failures persist `"Sync failed. Check the board identifier and provider availability."` on `Provider.error` in both `POST /api/providers/{name}/sync` and `worker.advance` recovery transactions.
- **Optional MCP Routing:** When `MCP_URL` is configured (default in `docker-compose.yml`), `providers.sync` routes discovery through `mcp_client.discover` -> MCP `search_jobs` tool (`mcp_servers/server.py`).

---

## Manual Job Import Channels

Jobs from manual-only portals (or any direct job description) enter the workspace through two explicit paths:

1. **Manual Job Entry (`POST /api/jobs`):** Accepts structured `JobInput` (`title`, `company`, `description`, optional `https` `url`, `location`, `skills`, `details`).
2. **Job Alert Email Import (`POST /api/jobs/email`):** Parses RFC email text (`RawEmail`) requiring a `Subject` header and a `text/plain` body. Sets `source: "email"` and `company: "Unspecified employer"` (intentionally avoiding guessing an employer from an aggregator `From` header).

---

## Automated Submission Status & Mock-Only Adapter Contract

| Context | Automated Submission Behavior |
|---|---|
| **Default Dev & Production (`worker.tick` / `worker.advance(uid)`)** | **Disabled.** `advance(uid, submission_adapter=None)` runs with `submission_adapter=None`. Queued `"applications"` runs skip job submission, mark the run `completed` with `"Manual action required. No provider is authorized to submit applications."`, and emit a `manual_action_required` notification. |
| **MCP Server (`submit_authorized_application`)** | Always returns `{"status": "manual_action_required", "reason": "No submission adapter has employer authorization."}`. |
| **Automated Tests Only (`httpx.MockTransport`)** | When an explicit `SubmissionAdapter` (`supports(job) -> bool`, `submit(job, resume, profile, screening_answers) -> dict`) is injected into `advance(uid, submission_adapter=...)`, `_submit_one` enforces: (1) `rule.state == "running"` & `cfg.mode == "automatic"`, (2) working hours in `cfg.timezone`, (3) `adapter.supports(job)`, (4) `job_selected(job, cfg)`, (5) `JobMatch` score >= `minimum_score` & `automatic_submission_eligible is True`, (6) latest-version approved `Resume` passing `validate_resume`, (7) approved non-empty `screening_answers` for every `job.details.screening_questions` item, plus duplicate guard and `daily_limit` across UTC-converted local day start. Commits `"submitting"` before invoking `submit()`, then transitions to `"applied"` (requiring non-empty `evidence` + setting `applied_at`), `"submission_unverified"` (on unverified/empty evidence/timeout/`OSError`/5xx), or `"failed"` — never auto-retrying uncertain or failed outcomes. |
