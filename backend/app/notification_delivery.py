"""Opt-in generic notices; claims persist before network calls; ambiguous results are not retried."""
import os
import re
import ssl
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from sqlalchemy import select, update
import httpx

from .operations import NotificationDelivery, utcnow


def enabled_channels():
    return [channel for channel in ("email", "telegram") if os.getenv("JOBPILOT_NOTIFY_" + channel.upper()) == "1"]


def enqueue(db, notification):
    channels = enabled_channels()
    if not channels:
        return
    db.flush()
    db.add_all(NotificationDelivery(notification_id=notification.id, channel=c) for c in channels)


def send(channel):
    message = "JobPilot has a new workspace notification. Sign in to your private workspace to review it."
    if channel == "email":
        host = os.environ["JOBPILOT_SMTP_HOST"]
        user = os.environ["JOBPILOT_SMTP_USER"]
        password = os.environ["JOBPILOT_SMTP_PASSWORD"]
        recipient = os.environ["JOBPILOT_NOTIFY_EMAIL_TO"]
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
            raise ValueError("Invalid SMTP host")
        mail = EmailMessage()
        mail["Subject"] = "JobPilot notification"
        mail["From"] = user
        mail["To"] = recipient
        mail.set_content(message)
        with smtplib.SMTP_SSL(host, 465, timeout=10, context=ssl.create_default_context()) as smtp:
            smtp.login(user, password)
            if smtp.send_message(mail):
                raise ValueError("Delivery not accepted")
    elif channel == "telegram":
        token = os.environ["JOBPILOT_TELEGRAM_BOT_TOKEN"]
        chat = os.environ["JOBPILOT_TELEGRAM_CHAT_ID"]
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?[0-9]+", chat):
            raise ValueError("Invalid Telegram configuration")
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            response = client.post("https://api.telegram.org/bot" + token + "/sendMessage",
                                   json={"chat_id": chat, "text": message})
            if response.status_code != 200 or response.json().get("ok") is not True:
                raise ValueError("Delivery not confirmed")
    else:
        raise ValueError("Unsupported channel")


def dispatch(sessions, sender=send, limit=10):
    channels = enabled_channels()
    if not channels:
        return 0
    with sessions.begin() as db:
        db.execute(update(NotificationDelivery).where(
            NotificationDelivery.state == "sending",
            NotificationDelivery.updated_at < utcnow() - timedelta(minutes=10)
        ).values(state="unverified", updated_at=utcnow()))
    sent = 0
    for _ in range(limit):
        with sessions.begin() as db:
            row = db.scalar(select(NotificationDelivery).where(
                NotificationDelivery.state == "queued", NotificationDelivery.channel.in_(channels)
            ).order_by(NotificationDelivery.id).limit(1).with_for_update(skip_locked=True))
            if row is None:
                break
            record_id, channel = row.id, row.channel
            row.state, row.updated_at = "sending", utcnow()
        state = "sent"
        try:
            sender(channel)
        except Exception:
            state = "unverified"
        with sessions.begin() as db:
            db.execute(update(NotificationDelivery).where(NotificationDelivery.id == record_id,
                NotificationDelivery.state == "sending").values(state=state, updated_at=utcnow()))
        sent += int(state == "sent")
    return sent
