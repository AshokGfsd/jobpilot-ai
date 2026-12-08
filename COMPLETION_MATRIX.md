# JobPilot consolidated acceptance register

Prior verified baseline: b36aa6d5adf9adef8a3664fc62fa714c31ec311b, Actions run 47956061922 (success). Changes in this commit require a new CI run.

Implemented code in this branch: job feed multi-board support, optional Remotive and Adzuna discovery, source metadata and refresh, stale posting and job-revision review checks, conservative eligibility, evidence-ranked AI resume generation with deterministic fallback, application queue and confirmation safeguards, interview evidence display, Tanglish, low-resource deployment, CI and ZIP packaging.

Provider setup: Remotive opt-in via REMOTIVE_ENABLED=1, category software-dev; Adzuna opt-in via ADZUNA_ENABLED=1, ADZUNA_APP_ID and ADZUNA_APP_KEY, country e.g. in, optional ADZUNA_SEARCH. Neither provider submits applications. Respect account rate limits; Remotive results are delayed and the original listing/source must be shown. Adzuna provides excerpts; read the original posting and do not infer a complete description. Do not publish or redistribute data contrary to provider terms. See https://remotive.com/remote-jobs/api and https://developer.adzuna.com/docs/terms_of_service.

Not yet verified or not fully implemented: real employer-authorized submission (requires employer-specific API permission and verified receipt), scheduled mail ingestion, complete MCP orchestration beyond discovery and existing tools, free-form AI rewriting with deterministic factual proof, configurable interview sessions/question counts, automatic semantic reindex/cache, independent security/visual audits, live model/provider smoke tests, target server benchmark, restore and production HTTPS verification. All remain release blockers if required for deployment. Do not equate mock tests with real integration verification. No real applications have been sent.

## Subsequent implementation

- Fixed Tanglish selector persistence, practice without a generated pack, and strong-match count filtering.
- Optional dedicated-folder IMAP alert import during discovery (bounded latest 50 messages, TLS, read-only; no mailbox modifications, no auto-opening links). User must configure a dedicated alert folder and authorized account; excerpts require review. This is not a general inbox sync or OAuth integration.
- Optional version-aware memory indexing on scheduled matching; existing manual index endpoint retained. Semantic reuse in resume/interview remains incomplete.
- Optional Redis single-inference lock, enabled in low-resource override. Not a durable inference queue; benchmark and contention tests still required.
- Latest previously verified baseline: cbd44e8867cf941566d1e6808a5555e79c9a35ee, 85 tests passed. This new revision requires its own CI. Other unresolved acceptance items above remain open.

- Added optional fixed-operation MCP routing for matching, validated resume drafting and interview generation, with local fallback. Set MCP_WORKFLOW_ENABLED=1 to opt in; requires authenticated internal MCP service. Model-selected arbitrary tools are not enabled. Full transport integration tests for these new paths are outstanding.
- Added selectable 5/10/15 question packs and pack IDs guarding stale practice responses. Practice history keeps the pack ID. Live model output quality and full multi-session interview persistence remain unverified.

- Implemented opt-in generic email/Telegram notices with persistent per-channel delivery claims and migration 0003. No actual external deliveries performed; credentials and live confirmation are required.
- Added separate full npm/Python audit gate and isolated database backup/restore row-count validation to CI; actual output required before claiming remediation or recovery success.

- Replaced vulnerable Vitest/Tinypool toolchain with Node 22 native tests, preserving all existing test cases. Removed unreachable dependencies from lockfile, retaining exact versions/integrity for remaining packages. Full audit and CI verification required.

- Semantic retrieval now reuses version-scoped approved evidence indexes in matching/resume/interview, with current-job vector caching and invalidation on feed refresh. Historical job snapshots use their own query, not the current job cache. Index chunks exclude contact and arbitrary unapproved fields. New mocked regression test requires CI.

- Added source-bound AI wording suggestions, explicit human approval, new profile version and new draft; earlier resumes remain unchanged. Model suggestions are never silently exported as facts. Added editable verified manual/email posting flow with revision check, snapshot preservation and match/embedding invalidation. New regression test requires CI; live Ollama paraphrase quality is not certified.

- Added opt-in employer gateway adapter with exact posting scopes, expiry, idempotency and receipt checks; worker performs a final revision/eligibility check, unsupported jobs remain reviewable. This is an integration contract, not an employer-provisioned API credential. No actual employer endpoint or application tested. Fixed feed fingerprint refresh, identity conflict handling and malformed Remotive URLs.

- Persistent interview-session archive with restore, scoped pack IDs, migration 0004, and small-batch generation for explicit 5/10/15 question counts; system design included in larger sets. Added regression and authenticated MCP transport tests for new career workflow tools. Actual model behavior still needs live verification.

- Added responsive route audit across 17 pages, 2 themes and desktop/mobile, synthetic screenshots and responsive overflow/button fixes. Added limited tracked-source hygiene scan before ZIP packaging. Added real local Ollama structured/embedding benchmark runner and opt-in CI smoke workflow. These are new implementation and verification tools; actual target host, independently reviewed visuals, and employer/email/Telegram credentials are external release checks, not claimed complete.
