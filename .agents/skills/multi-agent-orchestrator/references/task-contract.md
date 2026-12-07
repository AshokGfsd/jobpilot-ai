# Task and handoff contracts

## Task packet (send to actual specialist)
```yaml
task_id: T-001
mode: AUDIT_ONLY | IMPLEMENT | PLAN_ONLY
agent: specialist-name
required_skill: skills/specialist-name
objective: specific outcome
context: user requirements, project conventions, relevant prior results
depends_on: []
allowed_paths: []
forbidden_paths: []
allowed_actions: []
test_environment: local/staging/unknown
acceptance_criteria: []
evidence_required: []
deliverables: []
```
## Worker result
Task ID, actual agent session ID if exposed, status, skill used, scope, changed files, commands and results, evidence, findings, blockers, and handoff. Record unexposed IDs as unavailable rather than fabricating.

## Bug format
BUG-ID, title, category, severity, location, requirement/source, steps, expected, actual, evidence, impact, suggested correction, status (confirmed/suspected/blocked). Separate observed defects from hypotheses.

## Security result
Reviewer session ID, target identity, scope, verdict PASS/FAIL/BLOCKED, evidence, findings, unverified checks, residual risk, required remediation.

## Final report
1. Outcome and mode; 2. Agent assignments and actual statuses; 3. Changes or one-by-one findings; 4. Test matrix and evidence; 5. Final security gate with reviewed identity; 6. blockers, limitations and next actions.
