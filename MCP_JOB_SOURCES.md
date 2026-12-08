# External MCP job sources

Twelve selected connectors are registered. Six official read-only public servers use fixed endpoints. TheirStack supports OAuth and a documented API key alternative; the latter is supported by the discovery worker. Indeed is deliberately blocked: its current official documentation limits the MCP server to Claude connectors. We do not spoof a Claude client or reuse another application's OAuth tokens.

Community candidates (LinkedIn, Naukri, Foundit, JobSpy) are separately hosted and require documented permission, HTTPS Streamable HTTP endpoints and bearer authentication. JobPilot does not install or execute unreviewed scraping code, import cookies, bypass challenges, or call write tools. JobSpy's legacy SSE/stdio server needs a separately authorized compatible HTTP bridge; one is not bundled. Foundit's community server requires an authorized Apify account. No community integration is claimed live.

Run bash setup.sh, then use Job Discovery / Sources. The worker validates the live search tool's input schema against allowlisted arguments, accepts structured JSON jobs, and keeps descriptions marked incomplete pending verification. A source failure cannot erase results of another provider. Existing URL and content deduplication apply; recognized tracking parameters are removed from external MCP URLs. A live connection needs a target-host smoke test.

Schema-only probe (run privately; no applications or job searches):

    docker compose exec -T celery-worker python -m app.mcp_probe

Public endpoints are enabled by default; set SOURCE_MCP_ENABLED=0 in .env to disable. TheirStack key mode requires THEIRSTACK_MCP_ENABLED=1 and THEIRSTACK_API_KEY. Community mode requires SOURCE_MCP_ENABLED=1, SOURCE_MCP_URL, SOURCE_MCP_TOKEN and SOURCE_MCP_PERMISSION_REF in private .env. Do not paste secrets into chat or commit them. Rerun setup.sh after configuration.

Official references: https://docs.indeed.com/mcp , https://mcp.youth4work.com/docs , https://himalayas.app/docs/remote-jobs-mcp , https://jobicy.com/agents , https://www.dice.com/mcp-server , https://headcountlabs.com/docs/mcp-tools/ , https://theirstack.com/en/docs/cli . Workable's candidate MCP is separate from its recruiter MCP.

## Connection hub

Open Job source connections. Public MCP cards use Connect & start discovery (no login, no board slug). The existing schedule is preserved unless explicitly starting from stopped; a paused or emergency-stopped schedule is not restarted. Disconnect prevents future scheduled fetches and preserves saved jobs. Last successful sync is the evidence of a working connection; queued is not connected. For TheirStack, the documented API key alternative is currently implemented, not browser OAuth. Community hosting and permissions still require one-time administrator configuration. No credential entry is requested through chat.

## Browser OAuth account connections

Youth4work, Himalayas, Headcount Labs and TheirStack have account-login buttons on the source cards. OAuth uses HTTPS discovery, DCR or CIMD, PKCE S256, a one-time browser-bound callback and encrypted per-user token storage. The trusted public origin must be configured using scripts/configure-origin.py. Tokens are refreshed before expiry if the provider issues a refresh token; failures require reconnection. Headcount and TheirStack signed-in searches may spend account credits. No automatic write/apply tool is enabled. Provider metadata and account consent must be verified on the actual server; unsupported issuer domains or client registration fail closed. Disconnect deletes the local token, stops future discovery and retains saved jobs; revoke at the provider to revoke remote grants. Set optional MCP_OAUTH_VAULT_KEY to a private stable secret before first OAuth connection, otherwise the installation JWT secret is used with a separate derived encryption key. Rotating it requires reconnecting. Indeed and community providers retain their documented restrictions.

The callback is single-use and bound to the originating browser cookie and current workspace session. Reconnect replaces the previous local grant; public-mode connect explicitly forgets the local account grant. Rejected credentials require a new sign-in. Public connector and account connector modes are labeled separately.

### Himalayas web OAuth

For hosted HTTPS workspaces prefer the advertised Client ID Metadata Document (CIMD) flow over dynamic registration. Himalayas documents dynamic registration with loopback redirects. If CIMD is not advertised, fail closed and offer the public job-search connection instead. The account login button now reports safe OAuth setup errors (including HTTP status), not remote response bodies. A live login depends on the provider accepting the workspace's publicly reachable HTTPS client metadata document and callback. See https://github.com/Himalayas-App/himalayas-mcp#authentication .

## Optional LinkedIn container

See [LINKEDIN_SETUP.md](LINKEDIN_SETUP.md) for the pinned private Compose service and setup/login/status commands. Authorization is required. Schema verification and live job import are distinct.
