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
