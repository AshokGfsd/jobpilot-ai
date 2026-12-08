# Search, detail, rank and draft preparation

Inspired by the search/detail and ranking stages in the supplied AI Job Search guide, without installing Claude Code, Bun, LaTeX or an unauthorized scraper. JobPilot retains its existing approved-profile, MCP, Ollama, PDF/DOCX and interview workflows.

- Jobicy: documented get_job(id) tool, up to four lookups per search.
- Himalayas: documented get_job_details(company_slug, job_slug), up to four lookups per search.
- Headcount Labs: request descriptions=full in the existing search if the live input schema allows it. No extra record lookup, no automatic credit confirmation or billing changes.
- Full description requires a recognized body and matching identity. Summary, missing, truncated, unexpected and unverified data remain excerpts. Other sources retain their existing behavior.
- Do not overwrite a previously verified full description with a compact refresh. Strip hidden HTML and control characters from enriched descriptions; job content remains untrusted data, never instructions. A provider claim of full text is not independent proof that a posting is complete or active.
- Details use only the same configured provider session and returned identifiers, not arbitrary URLs, browser cookies, or unapproved scraping.
- In Jobs, **Discover & prepare drafts** explicitly replaces scheduled actions with discovery, matching and resume preparation in approval mode. Requires an approved profile and a configured source; refuses while a run is pending or the workspace is paused. Existing interval, filters and score threshold remain. The normal worker handles the durable queue. New automatic resume generation skips closed jobs and excerpts. Review resumes before use; interview preparation remains available through the existing application workflow.
- Existing LinkedIn community authorization guard is unchanged. The referenced upstream LinkedIn guest scraper explicitly warns automated use violates platform terms, so it is not enabled or packaged here.

Documentation:
https://jobicy.com/agents
https://himalayas.app/docs/remote-jobs-mcp
https://headcountlabs.com/docs/mcp-tools/
https://github.com/ai-job-search-dev/ai-job-search

Synthetic regression tests cover schema, identity, text cleanup and bounded detail calls. Live response shapes, quota behavior and deployment still need verification on the actual configured sources.
