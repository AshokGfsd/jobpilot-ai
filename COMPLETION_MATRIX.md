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
