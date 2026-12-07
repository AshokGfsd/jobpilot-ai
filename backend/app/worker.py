"""Durable run queue. Beat wakes a single dispatcher, workers claim records in PostgreSQL."""
import os
from datetime import timedelta
from zoneinfo import ZoneInfo

from celery import Celery
from sqlalchemy import select, update
from .automation import Rules, queue, rule_for
from .db import SessionLocal
from .models import Application, Job, JobMatch, Resume
from .operations import AutomationRule, AutomationRun, utcnow
from .providers import sync
from .services import (job_data, latest_profile, notify, owned, settings_for, store_match, store_resume)

celery = Celery("jobpilot", broker=os.getenv("REDIS_URL", "redis://redis:6379/0"))
celery.conf.update(task_ignore_result=True, task_serializer="json", accept_content=["json"],
    broker_connection_retry_on_startup=True, worker_prefetch_multiplier=1,
    beat_schedule={"advance-durable-queue": {"task":"jobpilot.tick", "schedule":30.0}})


@celery.task(name="jobpilot.tick")
def tick():
    with SessionLocal.begin() as db:
        now = utcnow()
        stale = db.scalars(select(AutomationRun).where(AutomationRun.status == "running",
                    AutomationRun.updated_at < now - timedelta(minutes=30)).with_for_update(skip_locked=True))
        for run in stale:
            run.status, run.result = "failed", "Worker stopped responding. Review completed work before retry."
            notify(db, run.user_id, "automation_failed", run.result)
        due = db.scalars(select(AutomationRule).where(AutomationRule.state == "running",
                    AutomationRule.next_run <= now).with_for_update(skip_locked=True))
        for rule in due:
            cfg = Rules(**rule.rules)
            if cfg.start_hour <= now.astimezone(ZoneInfo(cfg.timezone)).hour < cfg.end_hour:
                for action in cfg.actions:
                    queue(db, rule.user_id, action)
                rule.next_run = now + timedelta(hours=cfg.interval_hours)
            else:
                rule.next_run = now + timedelta(minutes=5)
    with SessionLocal() as db:
        users = db.scalars(select(AutomationRun.user_id).where(AutomationRun.status == "queued").distinct()).all()
    for uid in users:
        advance.delay(uid)


def job_selected(job, cfg):
    def found(value, choices):
        return any(term.strip() and term.casefold() in value.casefold() for term in choices)
    return (not found(job.company, cfg.company_blacklist) and not found(job.title, cfg.title_blacklist)
            and (not cfg.preferred_roles or found(job.title, cfg.preferred_roles))
            and (not cfg.preferred_locations or found(job.location, cfg.preferred_locations)))


def process_one(db, uid, action, key, cfg):
    if action == "discovery":
        return sync(db, uid, key)
    if action == "interviews":
        from .intelligence import prepare_interview
        application = owned(db, Application, uid, key)
        profile = latest_profile(db, uid)
        if not profile or application.interview or application.applied_at is None:
            return 0
        resume = owned(db, Resume, uid, application.resume_id)
        application.interview = prepare_interview(profile.data, job_data(owned(db, Job, uid, application.job_id)),
            resume.data, settings=settings_for(db, uid))
        return 1
    job = owned(db, Job, uid, key)
    if not job_selected(job, cfg):
        return 0
    if action == "matching":
        store_match(db, uid, job)
        return 1
    profile = latest_profile(db, uid)
    if not profile:
        return 0
    match = db.scalar(select(JobMatch).where(JobMatch.job_id == job.id, JobMatch.profile_version_id == profile.id))
    if not match or match.score < cfg.minimum_score:
        return 0
    existing = db.scalar(select(Resume.id).where(Resume.job_id == job.id,
        Resume.profile_version_id == profile.id, Resume.template == cfg.resume_template))
    if action == "resumes" and not existing:
        store_resume(db, uid, job, cfg.resume_template)
        return 1
    return 0


@celery.task(name="jobpilot.advance")
def advance(uid):
    with SessionLocal.begin() as db:
        rule = rule_for(db, uid, lock=True)
        if not rule or rule.state in ("paused", "emergency-stop"):
            return
        if db.scalar(select(AutomationRun.id).where(AutomationRun.user_id == uid, AutomationRun.status == "running")):
            return
        run = db.scalar(select(AutomationRun).where(AutomationRun.user_id == uid, AutomationRun.status == "queued")
                        .order_by(AutomationRun.id).limit(1).with_for_update())
        if not run:
            return
        rid, action, cfg = run.id, run.action, Rules(**rule.rules)
        run.status, run.updated_at = "running", utcnow()
    try:
        with SessionLocal() as db:
            model = Application if action == "interviews" else Job
            keys = cfg.providers if action == "discovery" else list(db.scalars(select(model.id).where(model.user_id == uid)))
        count = 0
        for key in keys if action != "applications" else ():
            with SessionLocal.begin() as db:
                run = db.get(AutomationRun, rid, with_for_update=True)
                rule = rule_for(db, uid)
                if not run or run.status != "running" or not rule:
                    return
                if rule.state == "paused":
                    run.status = "queued"
                    return
                count += process_one(db, uid, action, key, cfg)
                run.updated_at = utcnow()
        with SessionLocal.begin() as db:
            message = ("Manual action required. No provider is authorized to submit applications."
                       if action == "applications" else f"Processed {count} records.")
            result = db.execute(update(AutomationRun).where(AutomationRun.id == rid,
                AutomationRun.status == "running").values(status="completed", result=message, updated_at=utcnow()))
            if result.rowcount and action == "applications":
                notify(db, uid, "manual_action_required", message)
    except Exception:
        with SessionLocal.begin() as db:
            result = db.execute(update(AutomationRun).where(AutomationRun.id == rid,
                AutomationRun.status == "running").values(status="failed", result="Task failed. Check the provider, model and profile settings.", updated_at=utcnow()))
            if result.rowcount:
                notify(db, uid, "automation_failed", f"{action.capitalize()} failed. Review Automation Center.")
