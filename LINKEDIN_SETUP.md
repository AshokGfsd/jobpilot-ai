# Optional LinkedIn MCP Docker deployment

The upstream community connector is not an official LinkedIn job-search API. Use only with documented platform permission for the intended automated workflow. A reference records an administrator assertion, not proof of permission.

Pinned upstream image: stickerdaniel/linkedin-mcp-server:4.32.0. The service defaults off and publishes no MCP port. JobPilot connects by bearer token using an exact internal HTTP endpoint on a separate Docker network. The browser session volume is sensitive. The JobPilot worker allowlists search_jobs only; the upstream service itself has other tools, so never share its token.

## Install

From the existing JobPilot checkout:

    bash scripts/setup-linkedin.sh

Enter a real authorization reference when prompted. The script generates a private token, configures the internal endpoint, checks free storage, pulls the image and starts the optional Compose profile. Existing credentials, database and models are preserved. The 2 GiB memory and two-CPU caps are initial budgets, not measured requirements.

## Sign in for permitted account access

    bash scripts/setup-linkedin.sh login

The service stops while the upstream login viewer runs and restarts when it exits. The viewer binds only to 127.0.0.1:6080. Use a trusted SSH tunnel for remote access (ssh -L 6080:127.0.0.1:6080 USER@SERVER). Open the complete private URL printed in your terminal; never share it. Sign in yourself and complete provider verification normally. Do not expose the viewer publicly. The saved session remains in a named volume.

## Verify

    bash scripts/setup-linkedin.sh status

The probe checks the MCP schema without searching jobs. A healthy container and valid schema do not prove live account access. The upstream search returns job IDs and textual sections, not a normalized job collection; source-specific job result mapping and live discovery still need validation.

Disconnect in JobPilot stops scheduled discovery, not the upstream browser session. To retire the service, use docker compose --profile linkedin stop linkedin-mcp, disable LINKEDIN_MCP_ENABLED and remove the linkedin profile from .env. No volumes are removed automatically.
