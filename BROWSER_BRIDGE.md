# Local Chromium browser selection import

JobPilot's ordinary provider integrations use Streamable HTTP. This optional, deliberately restricted local bridge connects to Chrome DevTools MCP 1.15.0 over STDIO instead. The installed Chromium is not restarted. The existing LinkedIn community connector and its authorization requirements are unchanged.

## Setup on the actual Chromium desktop machine

1. Sign in manually and enable remote debugging at chrome://inspect/#remote-debugging. Close unrelated sensitive tabs; this upstream MCP is a powerful local browser debugger. Stop the separate MCP Inspector with Ctrl+C.
2. From the existing JobPilot checkout, run `bash scripts/setup-browser.sh` as the regular desktop user. It creates a private bridge token if missing, preserves all other .env values, rebuilds only backend and frontend using the low-resource Compose configuration, and starts the bridge in the foreground. No database migrations or model downloads are needed.
3. Open JobPilot > Sources > Connect Browser. If Chromium prompts, approve only this trusted local connection. Click Check connection to reverify. If the initial npm download or prompt times out, retry. No cookies or tokens need to be copied.
4. Open an individual LinkedIn job posting in its own tab (URL path /jobs/view/<id>), expand and manually highlight its description. Leave the selection intact and paste the direct posting URL into JobPilot. Confirm the capture. Review and supply the exact title, company and location, verify whether the description is complete, and save. Existing URL/fingerprint deduplication applies; if an older excerpt already exists, open the existing record and use its review/edit flow.
5. Open the saved job, calculate its match, prepare its resume and use the existing application/interview workflow. The bridge does not automatically submit applications or generate a prepared resume without user action.
6. Disconnect in JobPilot or press Ctrl+C in the bridge terminal. To restart without rebuilding, run `python3 -B scripts/browser-bridge.py` as the same desktop user.

## Security boundary

The bridge uses a Unix socket in .local/browser-bridge; only backend receives a read-only bind mount and an authentication token. No TCP listener is added. The directory is owner-controlled; the socket is accessible to container UID 10001 and requires the 256-bit token on every request. Local privileged users and the Docker administrator remain trusted. The UI checks the workspace Owner session and existing CSRF controls. The browser-facing process exposes only status, connect, disconnect and a single selected-text capture on a matching, directly opened LinkedIn posting. No arbitrary JavaScript, full-page snapshots, network inspection, cookie/storage access, navigation, searches, background retrieval or write tools are exposed. It does not send full page lists to JobPilot. Captured text is an untrusted draft and must be reviewed before import. No data is retained by the bridge. Use only content you are authorized to copy; automated portal access still needs applicable platform permission.

Remote debugging remains localhost-only. Do not forward port 9222 or share the Inspector or bridge token. For a fully separate browser trust boundary use a dedicated Chromium profile. This version targets the desktop's default Chromium profile and direct LinkedIn job URLs only. Other portals and arbitrary browser profiles are not supported yet. A connection status confirms the last probe and process liveness; Check connection performs a new MCP list_pages probe. This is a user-initiated import, not an official LinkedIn OAuth integration.

## Verification

Run `python3 -m pytest backend/tests/test_browser_bridge.py` in the configured backend test environment, or the repository's normal CI. Test actual Chrome access and selected-text capture on the desktop before relying on the integration. The unit tests use synthetic records and never contact a live account.
