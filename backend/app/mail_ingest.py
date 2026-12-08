"""Opt-in, dedicated-folder, read-only IMAP alert ingestion. No links are fetched."""
import hashlib
import imaplib
import os
import re
import ssl
from email import policy
from email.parser import BytesParser

from sqlalchemy import select
from .models import Job
from .schemas import JobInput
from .services import import_job, lock_user

MAX_BYTES = 200_000
MAX_MESSAGES = 50


def parse_alert(raw):
    if len(raw) > MAX_BYTES:
        return None
    message = BytesParser(policy=policy.default).parsebytes(raw)
    body = message.get_body(preferencelist=("plain",))
    subject = str(message.get("Subject", "")).strip()
    if not body or not subject:
        return None
    content = body.get_content()
    if not isinstance(content, str) or not content.strip():
        return None
    key = str(message.get("Message-ID", "")).strip().casefold() or hashlib.sha256(raw).hexdigest()
    return JobInput(title=subject[:300], company="Unspecified employer",
                    description=content.strip()[:150000],
                    details={"alert_message_hash": hashlib.sha256(key.encode()).hexdigest(),
                             "description_is_excerpt": True, "alert_review_required": True})


def sync_alert_mail(db, user_id):
    if os.getenv("JOB_ALERT_IMAP_ENABLED") != "1":
        return 0
    host = os.getenv("JOB_ALERT_IMAP_HOST", "")
    username = os.getenv("JOB_ALERT_IMAP_USER", "")
    password = os.getenv("JOB_ALERT_IMAP_PASSWORD", "")
    folder = os.getenv("JOB_ALERT_IMAP_FOLDER", "JobPilot")
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) or not username or not password:
        raise ValueError("Configure the dedicated job alert IMAP account")
    if not re.fullmatch(r"[A-Za-z0-9_. /-]{1,100}", folder) or folder.upper() == "INBOX":
        raise ValueError("Use a dedicated job-alert folder, not the main inbox")
    lock_user(db, user_id)
    seen = {row.details.get("alert_message_hash") for row in db.scalars(
        select(Job).where(Job.user_id == user_id, Job.source == "email"))}
    count = 0
    try:
        with imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=15) as mailbox:
            mailbox.login(username, password)
            status, _ = mailbox.select('"' + folder + '"', readonly=True)
            if status != "OK":
                raise ValueError("Job alert folder is unavailable")
            status, data = mailbox.uid("search", None, "ALL")
            if status != "OK":
                raise ValueError("Job alert search failed")
            for uid in data[0].split()[-MAX_MESSAGES:]:
                # PEEK and read-only selection never mark email as read.
                status, response = mailbox.uid("fetch", uid, "(BODY.PEEK[]<0." + str(MAX_BYTES + 1) + ">)")
                if status != "OK":
                    continue
                raw = next((part[1] for part in response if isinstance(part, tuple)
                            and isinstance(part[1], bytes)), b"")
                try:
                    job = parse_alert(raw)
                except (ValueError, TypeError, LookupError):
                    continue
                if not job or job.details["alert_message_hash"] in seen:
                    continue
                import_job(db, user_id, job, source="email")
                seen.add(job.details["alert_message_hash"])
                count += 1
    except (imaplib.IMAP4.error, OSError, ssl.SSLError):
        raise ValueError("Job alert mailbox unavailable; check the configured account and folder") from None
    return count
