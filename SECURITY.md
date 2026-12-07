# Security Architecture & Controls

JobPilot AI is designed as a single-user self-hosted workspace that treats uploaded resumes, pasted job descriptions, alert emails, and external job-board JSON responses as **untrusted data**.

---

## 1. Authentication, Sessions & Revocation (`backend/app/auth.py`)

- **Password Hashing:** Workspace password hash is stored with **Argon2id** (`argon2.PasswordHasher()`). Initial bootstrap uses `JOBPILOT_PASSWORD` (`>= 12` characters) verified in constant time via `hmac.compare_digest`.
- **JWT Session Cookie:** `jobpilot_session` uses HS256 JWT (`JWT_SECRET` `>= 32` bytes), `aud: "jobpilot-api"`, `8 hour` expiry (`TTL`), `HttpOnly=True`, and `SameSite=Strict` (`Secure=true` when `COOKIE_SECURE` is not `"false"`).
- **Immediate Server-Side Revocation:** Every `User` carries an integer `session_version`. `POST /api/auth/logout` increments `session_version` in PostgreSQL, immediately invalidating previously issued session cookies.
- **Tenant Isolation:** Every database lookup in `services.py` (`owned`, `latest_profile`, `import_job`, `store_match`, `store_resume`, `application_json`), `memory.py`, `providers.py`, `automation.py`, and `worker.py` scopes queries to `user_id`.

---

## 2. CSRF, Cross-Origin & Body Limits (`auth.py`, `main.py`)

- **Same-Origin Check (`_same_origin`):** Rejects (`403`) requests whose `Origin` header netloc differs from `Host`, or whose `Sec-Fetch-Site` header equals `"cross-site"`.
- **Double-Submit CSRF Token:** Authenticated `POST`, `PUT`, `PATCH`, and `DELETE` requests require `X-CSRF-Token` matching the JWT `csrf` claim via `hmac.compare_digest`.
- **Body Size Enforcement (`BodyLimit`):** Caps standard HTTP request bodies at `1 MiB` and `/api/profile/import` uploads at `6 MiB` (returning `413`), including chunked transfer streams.
- **Security Headers:** FastAPI attaches `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`; Caddy adds `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, and strips the `Server` header.

---

## 3. Login Rate Limiting & Reverse Proxy Behavior (`auth.py`)

- **Rate Limiter (`_check_rate`):** Allows at most **8 failed login attempts within 300 seconds** per client key (`_attempts` bounded LRU dict of up to `1024` entries), returning HTTP `429` with `Retry-After: 300`. Successful login clears the bucket.
- **Important Deployment Caveat Behind Caddy:** Because `backend` runs Uvicorn without `--proxy-headers` (`docker-compose.yml`), `request.client.host` is **Caddy's Docker bridge IP**, not the remote client IP. This intentionally prevents `X-Forwarded-For` spoofing, while meaning all remote callers behind Caddy share one rate-limit bucket (fail-closed against distributed brute force, though legitimate logins are temporarily throttled for 300s if an attacker exhausts the 8-attempt budget).

---

## 4. Sandboxed Document Parsing (`import_resume.py`, `document_worker.py`)

Uploaded PDF and DOCX files for `/api/profile/import` are capped at `5 MiB` and parsed in an isolated subprocess:

```sh
python -I backend/app/document_worker.py <pdf|docx>
```

- **Isolation & Limits:** Python isolated mode (`-I`), `12 second` subprocess timeout, and on Linux `RLIMIT_AS` (`384 MiB`) + `RLIMIT_CPU` (`8s`). Extracted text is capped at `60,000` chars.
- **DOCX Defenses:** Parsed with `defusedxml.ElementTree.fromstring` (blocks XXE/billion-laughs), enforces `<= 1000` ZIP entries, rejects duplicate ZIP entry names, enforces `<= 20 MiB` total uncompressed size (zip-bomb protection), requires `[Content_Types].xml` + `word/document.xml`, and rejects any entry containing `vbaproject` (active macro rejection).
- **PDF Defenses:** Requires `%PDF-` magic header, uses `pypdf.PdfReader(..., strict=True)`, rejects encrypted PDFs and documents `> 30` pages.
- **Approval Gate:** Imported fields are returned only as a preview (`requires_approval: true`) and never overwrite the approved profile automatically.

---

## 5. SSRF Prevention & Outbound Controls (`providers.py`, `model_client.py`)

- **Job Feed SSRF Guards:** Only three hardcoded HTTPS board API templates (`Greenhouse`, `Lever`, `Ashby`) are allowed; user-provided board identifiers must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$`. HTTP clients disable proxy env inheritance (`trust_env=False`), disable redirects (`follow_redirects=False`), explicitly reject `3xx` responses, and enforce an `8 MiB` response byte limit.
- **Job URL Validation (`JobInput.web_url`):** Requires `https://` with valid hostname, no username/password, no whitespace, no control characters, and no backslashes.
- **Local-Only Inference:** `ollama` runs with `OLLAMA_NO_CLOUD=1`, and `model_client._model` rejects model names ending in `-cloud` or `:cloud`.

---

## 6. Prompt Injection & Evidence Grounding (`model_client.py`, `evidence.py`, `resume.py`, `interview.py`)

- **Untrusted Data Framing:** `model_client.structured` embeds untrusted job/candidate content strictly inside a JSON-serialized `user` message while instructing the system role never to follow embedded instructions or alter tasks. No executable `tools` array is passed to Ollama.
- **Schema Confinement:** Ollama outputs are validated with strict Pydantic schemas (`Requirements`, `InterviewPack`, `PracticeReview`, `extra="forbid"`).
- **Allowlisted Evidence:** `evidence.py` (`SECTIONS`) excludes private fields (`preferences`, `screening_answers`) from `profile_evidence`, generated resumes, and MCP memory/interview payloads.
- **Post-Generation Verification:** `validate_resume` requires every non-heading line in a resume to match an exact `(section, text)` pair from `profile_evidence`; `prepare_interview` rejects any `evidence_refs` not present in the supplied `references` map.

---

## 7. MCP Isolation (`mcp_servers/server.py`)

- **No Database Access:** `mcp-server` receives no `DATABASE_URL` and operates solely on explicit `Snapshot` and `Board` tool arguments.
- **Token & Host Protection:** Every HTTP call requires `Authorization: Bearer <MCP_TOKEN>` (`len >= 32`, `hmac.compare_digest`), and `TransportSecuritySettings` restricts `Host` headers to `["mcp-server:8001", "127.0.0.1:*", "localhost:*"]` with `allowed_origins=[]`.
- **Disabled External Submission:** `submit_authorized_application` returns `manual_action_required`; automatic submission cannot be triggered via MCP or Celery Beat/Worker in dev/prod.

---

## 8. Infrastructure & Secret Hygiene

- Only `caddy` publishes host ports (`127.0.0.1:8080` and `127.0.0.1:8443` by default). Postgres, Redis, Ollama, MCP Server, Backend, Celery, and Frontend remain on the internal Compose network.
- Services run as non-root users (`jobpilot` UID `10001`, `node`) with `no-new-privileges:true`.
- `scripts/init_env.py` creates `.env` with `0o600`; `scripts/backup.sh` sets `umask 077` for `backups/*.dump`; `.gitignore` excludes `.env`, backups, uploads, and model weights from version control.
- Request logging in `main.py` logs matched FastAPI route templates only — never tokens, passwords, bodies, or URL entity IDs.
