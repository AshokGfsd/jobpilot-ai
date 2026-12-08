# Optional external notices
Default: disabled. Set these variables in private .env and recreate the API and worker. Use an authorized dedicated account/bot and your own destination.
Email: JOBPILOT_NOTIFY_EMAIL=1, JOBPILOT_SMTP_HOST, JOBPILOT_SMTP_USER, JOBPILOT_SMTP_PASSWORD, JOBPILOT_NOTIFY_EMAIL_TO. SMTP SSL port 465.
Telegram: JOBPILOT_NOTIFY_TELEGRAM=1, JOBPILOT_TELEGRAM_BOT_TOKEN, JOBPILOT_TELEGRAM_CHAT_ID.
Only generic notices are sent. No resume or candidate data is included. New notifications are queued transactionally; old notifications are not backfilled. Delivery attempts are claimed before sending; uncertain results are not retried automatically. Inspect notification_deliveries states in the private database. Credentials remain worker-only. Live delivery is not verified. Disable via flags and recreate services.
