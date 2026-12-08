# Consolidated hardening work

Baseline: 507536238e6ab1dae1a42ff3afa192878516d5e9

This branch is not a production release. Main is unchanged.

- Scheduled application runs now prepare reviewable packets without external submission, subject to score, coverage and preparation limits.
- Scheduled drafts can be reviewed, edited and replaced before approval; approval validates the attached resume.
- Provider confirmation fails closed on absent verification or ambiguous exceptions.
- State/profile checks precede the external submission boundary; an in-flight request cannot be recalled.
- Application records preserve a job snapshot and identify confirmation provenance.
- Interviews use the resume's historical profile version.
- Regression expectations cover absent verification and scheduled packets.

Verification: static source review only. Local clone failed due to unavailable GitHub DNS; no runtime results claimed. The existing implementation status describes the baseline.

Remaining: expanded providers, matching and AI grounding improvements, MCP expansion, full scheduling/concurrency verification, live integrations, Linux/Instabox benchmarks, CI, independent security review. External submissions remain disabled by default.

## Additional consolidated changes

- Multi-board configuration for existing providers (up to ten slugs, 120 characters total); partial board failures retain successful results.
- Retain source metadata when available, and normalize employment/workplace fields supplied by the provider.
- Match confidence uses evidence coverage; explicit experience and mandatory skill checks fail closed for submission. Existing score remains an estimate.
- Resume keyword coverage falls back to recognizable skills in descriptions. Resume generation remains evidence-selection based, not generative rewriting.
- Scheduled actions follow dependency order; default schedule includes preparation and interview work. Interrupted submitting records are flagged for manual reconciliation.

Outstanding: new job feed/authorized email integrations, freshness and update reconciliation, full MCP routing and live tool tests, semantic grounding and answer verification, shared inference queue, UI audit, verified security scans, real target benchmarks and ZIP verification. Real submission remains intentionally disabled. All new regression tests are authored but not yet executed.

## Deployment and language changes

- Tanglish option through backend API, MCP and frontend selectors.
- CPU candidate Compose override, configurable model retention and timeout, external Ollama URL, bounded logs, one loaded model by default.
- These changes do not provide a cross-process inference queue or a target hardware benchmark. Profile settings may override the model default. Existing stored settings should be reviewed before starting automation.
