"""Durable run queue. Beat wakes a single dispatcher, workers claim records in PostgreSQL."""
import os
from datetime import timedelta, timezone
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

import httpx
from celery import Celery
from sqlalchemy import func, or_, select, update
from .automation import Rules, queue, rule_for
from .db import SessionLocal
from .intelligence import validate_resume
from .models import Application, Job, JobMatch, ProfileVersion, Resume, User
from .operations import AutomationRule, AutomationRun, Provider, utcnow
from .providers import sync
from .services import (app_event, audit, job_data, latest_profile, lock_user, notify, owned,
                       settings_for, store_match, store_resume)

celery = Celery("jobpilot", broker=os.getenv("REDIS_URL", "redis://redis:6379/0"))
celery.conf.update(task_ignore_result=True, task_serializer="json", accept_content=["json"],
    broker_connection_retry_on_startup=True, worker_prefetch_multiplier=1,
    beat_schedule={"advance-durable-queue": {"task":"jobpilot.tick", "schedule":30.0}})


@runtime_checkable
class SubmissionAdapter(Protocol):
    """Explicit opt-in adapter interface for verified automatic application submission."""

    def supports(self, job: Job) -> bool: ...
    def submit(self, job: Job, resume: Resume, profile: ProfileVersion, screening_answers: list[dict]) -> dict: ...


@celery.task(name="jobpilot.tick")
def tick():
    with SessionLocal.begin() as db:
        now = utcnow()
        stale = db.scalars(select(AutomationRun).where(AutomationRun.status == "running",
                    AutomationRun.updated_at < now - timedelta(minutes=30)).with_for_update(skip_locked=True))
        for run in stale:
            run.status, run.result = "failed", "Worker stopped responding. Review completed work before retry."
            notify(db, run.user_id, "automation_failed", run.result)
            if run.action == "applications":
                interrupted = db.scalars(select(Application).where(
                    Application.user_id == run.user_id, Application.status == "submitting"
                ).with_for_update(skip_locked=True))
                for application in interrupted:
                    app_event(db, application, "submission_unverified",
                              "Interrupted submission; verify employer outcome before any new attempt")
        if os.getenv("AUTO_ONLINE_DISCOVERY") == "1":
            from .automation import bootstrap_online
            for uid in db.scalars(select(User.id).where(~User.id.in_(select(AutomationRule.user_id)))):
                bootstrap_online(db, uid)
        due = db.scalars(select(AutomationRule).where(AutomationRule.state == "running",
                    AutomationRule.next_run <= now).with_for_update(skip_locked=True))
        for rule in due:
            cfg = Rules(**rule.rules)
            if cfg.start_hour <= now.astimezone(ZoneInfo(cfg.timezone)).hour < cfg.end_hour:
                for action in ("discovery", "matching", "resumes", "applications", "interviews"):
                    if action not in cfg.actions:
                        continue
                    queue(db, rule.user_id, action)
                rule.next_run = now + timedelta(hours=cfg.interval_hours)
            else:
                rule.next_run = now + timedelta(minutes=5)
    with SessionLocal() as db:
        users = db.scalars(select(AutomationRun.user_id).where(AutomationRun.status == "queued").distinct()).all()
    for uid in users:
        advance.delay(uid)
    if os.getenv("JOBPILOT_NOTIFY_EMAIL") == "1" or os.getenv("JOBPILOT_NOTIFY_TELEGRAM") == "1":
        deliver_notifications.delay()


@celery.task(name="jobpilot.deliver_notifications")
def deliver_notifications():
    from .notification_delivery import dispatch
    return dispatch(SessionLocal)


def job_selected(job, cfg):
    def found(value, choices):
        return any(term.strip() and term.casefold() in value.casefold() for term in choices)
    return (not found(job.company, cfg.company_blacklist) and not found(job.title, cfg.title_blacklist)
            and (not cfg.preferred_roles or found(job.title, cfg.preferred_roles))
            and (not cfg.preferred_locations or found(job.location, cfg.preferred_locations)))


def _matched_screening_answers(job, profile_data):
    """Require approved, non-empty answers for every screening question on the job."""
    questions = (job.details or {}).get("screening_questions", [])
    if not isinstance(questions, list):
        return None
    raw_answers = profile_data.get("screening_answers", [])
    if not isinstance(raw_answers, list):
        return None
    approved_by_q = {}
    for entry in raw_answers:
        if not isinstance(entry, dict) or entry.get("approved") is not True:
            continue
        question = str(entry.get("question") or "").strip()
        answer = str(entry.get("answer") or "").strip()
        if question and answer:
            approved_by_q[question] = {"question": question, "answer": answer, "approved": True}
    matched = []
    for item in questions:
        question = item.get("question") if isinstance(item, dict) else item
        if not isinstance(question, str) or not question.strip():
            return None
        key = question.strip()
        if key not in approved_by_q:
            return None
        matched.append(approved_by_q[key])
    return matched


def _submit_one(uid, rid, job_id, submission_adapter):
    """Two-phase automatic submission checking all seven gates, duplicates and daily limit."""
    with SessionLocal.begin() as db:
        rule = rule_for(db, uid, lock=True)
        run = db.get(AutomationRun, rid, with_for_update=True)
        if not run or run.status != "running" or not rule:
            return "stop", 0
        if rule.state == "paused":
            run.status = "queued"
            return "stop", 0
        cfg = Rules(**rule.rules)
        if rule.state != "running" or cfg.mode != "automatic":
            return "continue", 0
        now = utcnow()
        if not (cfg.start_hour <= now.astimezone(ZoneInfo(cfg.timezone)).hour < cfg.end_hour):
            return "continue", 0

        lock_user(db, uid)
        job = db.scalar(select(Job).where(Job.user_id == uid, Job.id == job_id))
        if not job or not submission_adapter.supports(job) or not job_selected(job, cfg) or (job.details or {}).get("feed_status") == "not_seen" or (job.details or {}).get("is_closed") is True:
            return "continue", 0

        dup_filters = [Application.job_id == job.id, Job.fingerprint == job.fingerprint]
        if job.url:
            dup_filters.append(Job.url == job.url)
        if db.scalar(select(Application.id).join(Job, Application.job_id == Job.id)
                     .where(Application.user_id == uid, or_(*dup_filters)).limit(1)):
            return "continue", 0

        local_day_start = now.astimezone(ZoneInfo(cfg.timezone)).replace(hour=0, minute=0, second=0, microsecond=0)
        utc_day_start = local_day_start.astimezone(timezone.utc)
        submitted_today = db.scalar(
            select(func.count()).select_from(Application).where(
                Application.user_id == uid,
                or_(
                    Application.applied_at >= utc_day_start,
                    (Application.status.in_(("submitting", "submission_unverified")))
                    & (Application.created_at >= utc_day_start),
                ),
            )
        ) or 0
        if submitted_today >= cfg.daily_limit:
            return "continue", 0

        profile = latest_profile(db, uid)
        if not profile:
            return "continue", 0
        match = db.scalar(select(JobMatch).where(
            JobMatch.user_id == uid, JobMatch.job_id == job.id, JobMatch.profile_version_id == profile.id
        ))
        if not match or match.score < cfg.minimum_score or match.data.get("evidence_coverage", 0) < 60:
            return "continue", 0
        if (match.data.get("eligibility") or {}).get("automatic_submission_eligible") is not True:
            return "continue", 0

        resume = db.scalar(select(Resume).where(
            Resume.user_id == uid, Resume.job_id == job.id,
            Resume.profile_version_id == profile.id, Resume.approved.is_(True)
        ).order_by(Resume.id.desc()).limit(1))
        if not resume or not isinstance(resume.data, dict) or not isinstance(resume.data.get("text"), str) or resume.data.get("job_revision", 0) != job.details.get("job_revision", 0):
            return "continue", 0
        if not validate_resume(profile.data, resume.data["text"])["valid"]:
            return "continue", 0

        screening_answers = _matched_screening_answers(job, profile.data)
        if screening_answers is None:
            return "continue", 0

        application = Application(
            user_id=uid,
            job_id=job.id,
            resume_id=resume.id,
            status="submitting",
            snapshot={"mode": cfg.mode, "match": match.data, "screening_answers": screening_answers,
                      "confirmation_source": "unverified", "job": job_data(job)},
        )
        db.add(application)
        db.flush()
        for stage, description in (
            ("discovered", "Job imported"),
            ("matched", "Match attached"),
            ("shortlisted", "Job selected for application"),
            ("resume_generated", "Approved resume attached"),
            ("submitting", "Automatic submission started"),
        ):
            app_event(db, application, stage, description)
        run.updated_at = utcnow()
        app_id, job_title, job_company = application.id, job.title, job.company
        for obj, attrs in (
            (job, ("id", "title", "company", "description", "url", "location", "source", "skills", "details")),
            (resume, ("id", "job_id", "profile_version_id", "template", "data", "approved")),
            (profile, ("id", "version", "data")),
        ):
            for attr in attrs:
                getattr(obj, attr)
            db.expunge(obj)

    # Last state check before the provider call; an in-flight request cannot be recalled.
    with SessionLocal.begin() as db:
        rule = rule_for(db, uid, lock=True)
        run = db.get(AutomationRun, rid, with_for_update=True)
        record = db.get(Application, app_id, with_for_update=True)
        current = latest_profile(db, uid)
        current_job = db.scalar(select(Job).where(Job.user_id == uid, Job.id == job.id))
        current_resume = db.scalar(select(Resume).where(Resume.user_id == uid, Resume.id == resume.id))
        current_match = db.scalar(select(JobMatch).where(JobMatch.user_id == uid, JobMatch.job_id == job.id,
                                                        JobMatch.profile_version_id == profile.id))
        live_cfg = Rules(**rule.rules) if rule else None
        if (not rule or rule.state != "running" or not run or run.status != "running"
                or not record or record.status != "submitting" or not current or current.id != profile.id
                or live_cfg.mode != "automatic" or not current_job or not current_resume or not current_resume.approved
                or current_job.details.get("job_revision", 0) != job.details.get("job_revision", 0)
                or current_job.details.get("feed_status") == "not_seen" or current_job.details.get("is_closed") is True
                or current_resume.data != resume.data or not current_match or current_match.score < live_cfg.minimum_score
                or current_match.data.get("evidence_coverage", 0) < 60
                or (current_match.data.get("eligibility") or {}).get("automatic_submission_eligible") is not True
                or not job_selected(current_job, live_cfg) or not submission_adapter.supports(current_job)
                or not (live_cfg.start_hour <= utcnow().astimezone(ZoneInfo(live_cfg.timezone)).hour < live_cfg.end_hour)):
            if record and record.status == "submitting":
                app_event(db, record, "manual_action_required", "Submission cancelled before provider request")
            return "stop", 0
    outcome, evidence, reason = "submission_unverified", "", "Submission could not be verified"
    try:
        result = submission_adapter.submit(job, resume, profile, screening_answers)
        if isinstance(result, dict):
            raw_status = str(result.get("status") or "").strip().lower()
            evidence = str(result.get("evidence") or result.get("receipt") or result.get("confirmation") or "").strip()
            verified = result.get("verified", False)
            if raw_status == "failed":
                outcome = "failed"
                reason = str(result.get("reason") or "Submission rejected by provider")[:400]
            elif raw_status == "applied" and verified is True and evidence:
                outcome = "applied"
                reason = "Automatic submission confirmed"
            else:
                outcome = "submission_unverified"
                reason = str(result.get("reason") or "Submission receipt was missing or unverified")[:400]
    except (TimeoutError, OSError, httpx.TimeoutException, httpx.TransportError):
        outcome = "submission_unverified"
        reason = "Submission transport timed out or disconnected before confirmation"
    except httpx.HTTPStatusError as exc:
        if exc.response is not None and exc.response.status_code >= 500:
            outcome = "submission_unverified"
            reason = "Provider returned a server error before confirmation"
        else:
            outcome = "failed"
            reason = "Provider rejected the submission request"
    except Exception:
        outcome = "submission_unverified"
        reason = "Unexpected submission failure; verify provider outcome before retrying"

    with SessionLocal.begin() as db:
        application = db.get(Application, app_id, with_for_update=True)
        if application:
            if outcome == "applied":
                application.evidence = evidence
                application.snapshot = {**application.snapshot, "confirmation_source": "provider_verified"}
                application.applied_at = utcnow()
                app_event(db, application, "applied", reason)
                notify(db, uid, "applied", f"Application submitted for {job_title} at {job_company}")
            elif outcome == "submission_unverified":
                if evidence:
                    application.evidence = evidence
                app_event(db, application, "submission_unverified", reason)
                notify(db, uid, "submission_unverified", f"Submission unverified for {job_title} at {job_company}")
            else:
                app_event(db, application, "failed", reason)
                notify(db, uid, "application_failed", f"Automatic submission failed for {job_title} at {job_company}")
        run = db.get(AutomationRun, rid, with_for_update=True)
        if run:
            run.updated_at = utcnow()
    return "continue", (1 if outcome == "applied" else 0)


def prepare_packet(db, uid, job, cfg):
    """Prepare a reviewable application without approving or submitting on behalf of the user."""
    lock_user(db, uid)
    if db.scalar(select(Application.id).where(Application.user_id == uid, Application.job_id == job.id)):
        return 0
    if cfg.daily_limit == 0:
        return 0
    start = utcnow().astimezone(ZoneInfo(cfg.timezone)).replace(
        hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    packets_today = db.scalar(select(func.count()).select_from(Application).where(
        Application.user_id == uid, Application.created_at >= start)) or 0
    if packets_today >= cfg.daily_limit:
        return 0
    profile = latest_profile(db, uid)
    if not profile or (job.details or {}).get("is_closed") is True or (job.details or {}).get("feed_status") == "not_seen":
        return 0
    match = db.scalar(select(JobMatch).where(JobMatch.job_id == job.id, JobMatch.profile_version_id == profile.id))
    if match is None:
        match = store_match(db, uid, job)
    if (match.score < cfg.minimum_score or match.data.get("evidence_coverage", 0) < 60
            or (match.data.get("eligibility") or {}).get("status") == "fail"):
        return 0
    resume = db.scalar(select(Resume).where(Resume.user_id == uid, Resume.job_id == job.id,
        Resume.profile_version_id == profile.id).order_by(Resume.approved.desc(), Resume.id.desc()).limit(1))
    if not resume or resume.data.get("job_revision", 0) != job.details.get("job_revision", 0):
        resume = store_resume(db, uid, job, cfg.resume_template)
    if not validate_resume(profile.data, resume.data["text"])["valid"]:
        return 0
    answers = _matched_screening_answers(job, profile.data)
    record = Application(user_id=uid, job_id=job.id, resume_id=resume.id, status="pending_approval",
        snapshot={"mode": cfg.mode, "match": match.data, "screening_answers": answers or [],
                  "screening_review_required": answers is None, "scheduled_packet": True,
                  "confirmation_source": "unverified", "job": job_data(job)})
    db.add(record)
    db.flush()
    for stage, description in (("discovered", "Job imported"), ("matched", "Match attached"),
        ("shortlisted", "Job selected by automation"), ("resume_generated", "Resume draft attached"),
        ("pending_approval", "Review the resume and screening answers before applying")):
        app_event(db, record, stage, description)
    notify(db, uid, "pending_approval", f"Review application for {job.title} at {job.company}")
    return 1


def process_one(db, uid, action, key, cfg):
    if action == "discovery":
        return sync(db, uid, key)
    if action == "interviews":
        from .intelligence import prepare_interview
        application = owned(db, Application, uid, key)
        if application.interview or application.applied_at is None:
            return 0
        resume = owned(db, Resume, uid, application.resume_id)
        profile = owned(db, ProfileVersion, uid, resume.profile_version_id)
        settings = settings_for(db, uid)
        job = owned(db, Job, uid, application.job_id)
        selected_job = application.snapshot.get("job") or job_data(job)
        from .memory import rank_for_job
        settings["semantic_evidence_refs"] = rank_for_job(db, profile, job, settings, historical_job=selected_job)
        result = prepare_interview(
            profile.data,
            selected_job,
            resume.data,
            language=settings.get("language", "en"),
            settings=settings,
        )
        from uuid import uuid4
        from .services import preserve_interview_pack
        application.interview = {**result, "profile_version": profile.version, "resume_id": resume.id, "pack_id": uuid4().hex}
        preserve_interview_pack(db, application)
        audit(db, uid, "interview.generated", application.id)
        return 1
    job = owned(db, Job, uid, key)
    if not job_selected(job, cfg):
        return 0
    if action == "matching":
        store_match(db, uid, job)
        return 1
    if action == "applications":
        return prepare_packet(db, uid, job, cfg)
    profile = latest_profile(db, uid)
    if not profile:
        return 0
    match = db.scalar(select(JobMatch).where(JobMatch.job_id == job.id, JobMatch.profile_version_id == profile.id))
    if not match or match.score < cfg.minimum_score or match.data.get("evidence_coverage", 0) < 60 or (match.data.get("eligibility") or {}).get("status") == "fail" or (job.details or {}).get("feed_status") == "not_seen":
        return 0
    existing = db.scalar(select(Resume).where(Resume.job_id == job.id,
        Resume.profile_version_id == profile.id, Resume.template == cfg.resume_template).order_by(Resume.id.desc()).limit(1))
    if action == "resumes" and (job.details.get("description_is_excerpt") is True or job.details.get("alert_review_required") is True or job.details.get("is_closed") is True):
        return 0
    if action == "resumes" and (not existing or existing.data.get("job_revision", 0) != job.details.get("job_revision", 0)):
        store_resume(db, uid, job, cfg.resume_template)
        return 1
    return 0


@celery.task(name="jobpilot.advance")
def advance(uid, submission_adapter=None):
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
    current_key = None
    try:
        configured = False
        if action == "applications" and cfg.mode == "automatic" and submission_adapter is None:
            from .submission_gateway import configured_adapter
            submission_adapter = configured_adapter()
            configured = submission_adapter is not None
        with SessionLocal() as db:
            model = Application if action == "interviews" else Job
            keys = cfg.providers if action == "discovery" else list(db.scalars(select(model.id).where(model.user_id == uid)))
        count = 0
        if action == "discovery" and os.getenv("JOB_ALERT_IMAP_ENABLED") == "1":
            from .mail_ingest import sync_alert_mail
            with SessionLocal.begin() as db:
                run = db.get(AutomationRun, rid, with_for_update=True)
                if not run or run.status != "running":
                    return
                try:
                    with db.begin_nested():
                        count += sync_alert_mail(db, uid)
                except ValueError:
                    notify(db, uid, "alert_mail_unavailable", "Job alert mailbox unavailable; online discovery continues.")
        if action == "matching" and os.getenv("AUTO_MEMORY_INDEX") == "1":
            from .memory import ensure_memory_index
            try:
                with SessionLocal.begin() as db:
                    if settings_for(db, uid).get("use_models"):
                        ensure_memory_index(db, uid)
            except Exception:
                with SessionLocal.begin() as db:
                    notify(db, uid, "memory_index_unavailable", "Automatic memory indexing unavailable; matching uses its normal fallback.")
        if action == "applications" and submission_adapter is not None:
            if not isinstance(submission_adapter, SubmissionAdapter):
                raise ValueError("Invalid submission adapter")
            for key in keys:
                current_key = key
                flow, delta = _submit_one(uid, rid, key, submission_adapter)
                count += delta
                if flow == "stop":
                    return
                # Unsubmitted jobs still enter the ordinary review workflow with the configured adapter.
                if configured and not delta:
                    with SessionLocal.begin() as db:
                        live_run = db.get(AutomationRun, rid, with_for_update=True)
                        live_rule = rule_for(db, uid)
                        if not live_run or live_run.status != "running" or not live_rule or live_rule.state != "running":
                            return
                        candidate = owned(db, Job, uid, key)
                        if job_selected(candidate, cfg):
                            count += prepare_packet(db, uid, candidate, cfg)
        else:
            discovery_failed = False
            for key in keys:
                current_key = key
                with SessionLocal.begin() as db:
                    run = db.get(AutomationRun, rid, with_for_update=True)
                    rule = rule_for(db, uid)
                    if not run or run.status != "running" or not rule:
                        return
                    if rule.state == "paused":
                        run.status = "queued"
                        return
                    if rule.state == "emergency-stop":
                        run.status = "cancelled"
                        return
                    if action == "discovery":
                        try:
                            with db.begin_nested():
                                count += process_one(db, uid, action, key, cfg)
                        except ValueError as exc:
                            discovery_failed = True
                            db.execute(update(Provider).where(Provider.user_id == uid, Provider.name == key)
                                       .values(error=str(exc)[:200]))
                    else:
                        count += process_one(db, uid, action, key, cfg)
                    run.updated_at = utcnow()
            if discovery_failed:
                current_key = None
                raise ValueError("At least one provider failed; successful results were retained")
        with SessionLocal.begin() as db:
            manual_applications = action == "applications" and submission_adapter is None
            message = (f"Prepared {count} review packet(s). Manual action required; no authorized submission adapter."
                       if manual_applications else f"Processed {count} records.")
            result = db.execute(update(AutomationRun).where(AutomationRun.id == rid,
                AutomationRun.status == "running").values(status="completed", result=message, updated_at=utcnow()))
            if result.rowcount and manual_applications:
                notify(db, uid, "manual_action_required", message)
    except Exception:
        with SessionLocal.begin() as db:
            if action == "discovery" and current_key is not None:
                db.execute(update(Provider).where(Provider.user_id == uid, Provider.name == current_key)
                    .values(error="Sync failed. Check the board identifier and provider availability."))
            result = db.execute(update(AutomationRun).where(AutomationRun.id == rid,
                AutomationRun.status == "running").values(status="failed",
                result="Task failed. Check the provider, model and profile settings.", updated_at=utcnow()))
            if result.rowcount:
                notify(db, uid, "automation_failed", f"{action.capitalize()} failed. Review Automation Center.")
