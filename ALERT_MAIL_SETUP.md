# Dedicated job-alert mail import

Opt-in only. Create a dedicated folder named JobPilot and configure your mail provider to route job alert emails into it. Use an account/app password explicitly authorized for IMAP access (do not use a primary account password). Prefer a separate mailbox solely for job alerts.

Set these in private .env, never commit credentials:

    JOB_ALERT_IMAP_ENABLED=1
    JOB_ALERT_IMAP_HOST=your-mail-provider
    JOB_ALERT_IMAP_USER=your-dedicated-account
    JOB_ALERT_IMAP_PASSWORD=your-authorized-app-password
    JOB_ALERT_IMAP_FOLDER=JobPilot
    AUTO_MEMORY_INDEX=1

Recreate celery-worker to apply configuration. Start discovery in Automation Center; the worker reads up to 50 recent messages, with TLS and read-only folder selection. Message-ID hashes and existing job dedupe prevent most repeated imports. It never marks mail read, deletes, sends, or opens links. Imported emails are excerpts with unspecified employer: inspect and correct the job before applying. No live mailbox validation has been performed. Disable by removing credentials and setting JOB_ALERT_IMAP_ENABLED=0.
