# Automatic online discovery

The Jobs screen queues online searches and refreshes every ten seconds. Setup enables read-only scheduling for new accounts without an existing automation rule. Existing stopped/paused/emergency schedules are not silently restarted. Click **Find jobs online** to enable discovery in an existing stopped workspace. No manual posting imports are required.

- Jobicy: documented free public API, profile keywords, attribution, remote eligibility and status checks.
- Jooble: authorized search API; set JOOBLE_ENABLED=1 and JOOBLE_API_KEY in .env. https://in.jooble.org/api/about
- Google Jobs via SerpApi: set GOOGLE_JOBS_ENABLED=1 and SERPAPI_API_KEY after checking terms and quotas. https://serpapi.com/google-jobs-api. Actual apply links may be from LinkedIn, Indeed, Naukri, Foundit and others, but coverage is not guaranteed. This is not direct portal API access.
- Existing employer feeds and dedicated IMAP alert mailbox remain available. No portal login scraping or CAPTCHA bypass.
- Only role/location search preferences are sent (default software developer / India). Existing URL/content deduplication applies. Aggregator snippets require review; they do not authorize automatic application.
- Searches refresh no more often than six hours per provider. API-key sources query the first role and location per run. Jobicy queries up to four roles, no geographic filtering (eligibility is retained).
- After editing .env rerun bash setup.sh and click Find jobs online to include newly enabled sources. Paid/credentialed sources default off. Live provider responses require verification on target host.

Portal alerts are also parsed into individual titled direct-link listings in the dedicated read-only IMAP folder. Configure alert subscriptions and mailbox access once; no per-job copy/paste. See ALERT_MAIL_SETUP.md for supported links and limitations.
