# JobPilot AI coding-agent handoff

## Start here

The owner wants a self-hosted personal career workspace. The acceptance path is profile approval → job import → explainable match → grounded resume → application approval → confirmed tracking → interview practice. Updating a profile must affect future materials and preserve the version used for an existing application. Read PLAN.md for the phase order and IMPLEMENTATION_STATUS.md for the latest verification record. Use synthetic profiles and jobs for testing.

## Ownership and contracts

| Area | Files | Contract for the next agent |
| --- | --- | --- |
| Sessions and data | backend/app/auth.py, db.py, models.py, schemas.py, services.py | Scope every lookup to the signed-in user. Mutations require the CSRF cookie value in X-CSRF-Token. Service helpers flush. The caller owns commit and rollback. |
| Profile and applications | backend/app/main.py, career_api.py, application_api.py, and backend/migrations | Save approved profile changes with base_version. A resume references a job and an immutable profile version. Require evidence before tracking a submission as applied. |
| Intelligence | backend/app/intelligence.py, evidence.py, model_client.py, matching.py, resume.py, interview.py, import_resume.py, document_worker.py | Use approved evidence for claims. Treat imported text as data. Preserve model-unavailable and schema-validation errors in the UI. |
| Semantic memory | backend/app/memory.py | Index a specific approved version and embedding model. Rebuild the index after either changes. |
| Discovery | backend/app/providers.py | Board identifiers are validated slugs on three fixed HTTPS API hosts. All other portals use manual import. Never fetch an arbitrary pasted URL. |
| Scheduling | backend/app/automation.py, operations.py and worker.py | PostgreSQL owns schedule and run state. Queue requests idempotently. Check cancellation at job boundaries. |
| Dashboard | frontend/app, frontend/components, frontend/lib | Same-origin API under /api. Keep fetch, typed error handling and CSRF in frontend/lib/api.ts. Use real response data for all views. |
| Deployment | docker-compose.yml, infrastructure, scripts | Expose only Caddy. Keep credentials, uploaded documents, database dumps, and model weights outside Git and the source ZIP. |

## Working across agents

Assign one writer per file. Coordinate schema and endpoint changes with the dashboard before editing. Use independent sessions for QA and final security review. Tie the final review to the SHA-256 of the delivered ZIP. For each handoff record changed paths, exact commands, test counts, environment and remaining blockers. Treat an interrupted session as unfinished until its changes run through their normal entry points.

## Verification order

1. Recreate dependencies from backend/requirements.lock and frontend/package-lock.json. Use Python 3.12.
2. Validate Compose and run migrations against a disposable PostgreSQL database with the vector extension.
3. Run backend tests and frontend tests/build. Exercise import, rescore, resume approval and export, manual confirmation, idempotent duplicate import and rejected stale profile edits.
4. Start the isolated stack with a generated test password. Test the browser workflow, an offline Ollama response and restart persistence.
5. Verify authorized-board discovery with a fixture and test automatic submission only with a mock transport. Keep external application submission disabled in development.
6. Rerun checks after a fix. Update IMPLEMENTATION_STATUS.md with evidence before packaging.

## Scope decisions

The project started with the installed .agents bundle and an unborn Git branch. No production account, company-owned application credentials, deployment hostname or server specifications were supplied. Board feed access is configurable. Real employer submission needs documented permission and verified confirmation. Deployment preparation is authorized. Publishing personal data or submitting real applications requires separate authorization.
