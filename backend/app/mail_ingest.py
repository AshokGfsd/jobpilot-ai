"""Opt-in, dedicated-folder, read-only IMAP alert ingestion. No links are fetched."""
import hashlib
import imaplib
import os
import re
import ssl
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from urllib.parse import urlsplit, parse_qs, urlencode
from .online_jobs import safe_link, portal_label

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


class AlertLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.active = None
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.active = [dict(attrs).get("href"), []]

    def handle_data(self, data):
        if self.active:
            self.active[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.active:
            self.links.append((self.active[0], " ".join(" ".join(self.active[1]).split())))
            self.active = None


def portal_posting(raw):
    url = safe_link(raw)
    if not url:
        return None
    p = urlsplit(url)
    portal = portal_label(url, "")
    query = parse_qs(p.query)
    path = p.path.rstrip("/")
    if portal == "LinkedIn" and re.fullmatch(r"/(?:comm/)?jobs/view/(?:[a-zA-Z0-9_-]+-)?[0-9]+", path):
        path = "/jobs/view/" + path.split("/")[-1].split("-")[-1]
        return portal, "https://www.linkedin.com" + path
    if portal == "Indeed" and path in {"/viewjob", "/rc/clk", "/pagead/clk"}:
        jk = query.get("jk", [""])[0]
        if re.fullmatch(r"[A-Za-z0-9]{8,64}", jk):
            return portal, p._replace(path="/viewjob", query=urlencode({"jk":jk})).geturl()
    if portal == "Naukri" and (path.startswith("/job-listings-") or path.startswith("/job-listings/")):
        return portal, p._replace(query="").geturl()
    if portal == "Foundit" and path.startswith("/job/"):
        return portal, p._replace(query="").geturl()
    if portal == "Wellfound" and path.startswith("/jobs/"):
        return portal, p._replace(query="").geturl()
    return None


def parse_portal_alerts(raw):
    """Extract individual job links from authorized alert emails, not generic click trackers."""
    if len(raw) > MAX_BYTES:
        return []
    message = BytesParser(policy=policy.default).parsebytes(raw)
    html = message.get_body(preferencelist=("html",))
    if not html or html.get_content_type() != "text/html":
        return []
    content = html.get_content()
    if not isinstance(content, str):
        return []
    parser = AlertLinks()
    parser.feed(content)
    message_key = str(message.get("Message-ID","")).strip().casefold() or hashlib.sha256(raw).hexdigest()
    result, seen = [], set()
    for link, title in parser.links[:200]:
        posting = portal_posting(link)
        if not posting or not 4 <= len(title) <= 300:
            continue
        # Generic buttons do not provide a trustworthy role title.
        if re.fullmatch(r"(?:view|see|apply|open|read|find|check)(?:\s+(?:job|jobs|now|details|more|posting|position|listing|all|here|this|today))*[.!]?", title, re.I):
            continue
        portal, url = posting
        if url in seen:
            continue
        seen.add(url)
        result.append(JobInput(title=title, company="Unspecified employer",
            description="Job alert listing: " + title + ". Full employer and requirements must be checked at the original posting.",
            url=url, details={"portal_source":portal, "attribution":portal, "discovery_method":"email_alert",
            "description_is_excerpt":True,"alert_review_required":True,
            "alert_message_hash":hashlib.sha256((message_key+"|"+url).encode()).hexdigest()}))
        if len(result) >= 30:
            break
    return result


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
                    jobs = parse_portal_alerts(raw)
                except (ValueError, TypeError, LookupError):
                    continue
                for job in jobs:
                    if job.details["alert_message_hash"] in seen:
                        continue
                    existing = db.scalar(select(Job.id).where(Job.user_id == user_id, Job.url == job.url).limit(1))
                    if existing is None:
                        import_job(db, user_id, job, source="email")
                        count += 1
                    seen.add(job.details["alert_message_hash"])
    except (imaplib.IMAP4.error, OSError, ssl.SSLError):
        raise ValueError("Job alert mailbox unavailable; check the configured account and folder") from None
    return count
