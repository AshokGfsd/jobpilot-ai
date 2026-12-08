"""User-scoped database operations. The caller commits the whole workflow."""
import hashlib
import os
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, or_, select

from .models import (Application, ApplicationEvent, AuditLog, Certification, Company, Education,
                     Experience, InterviewAnswer, Job, JobMatch, Notification, Preference, Profile,
                     ProfileVersion, Project, Resume, Setting, Skill, User)


DEFAULT_WEIGHTS = dict(skills=35, experience=20, role=15, projects=10, location=10, education=5, salary=5)


def settings_for(db, user_id):
    defaults = {"ollama_model": os.getenv("OLLAMA_MODEL", "qwen3:8b"),
                "ollama_embedding_model": os.getenv("OLLAMA_EMBEDDING_MODEL", "bge-m3"),
                "scoring_weights": DEFAULT_WEIGHTS, "use_models": True, "minimum_score": 85, "daily_limit": 5,
                "application_mode": "approval", "language": "en"}
    record = db.scalar(select(Setting).where(Setting.user_id == user_id))
    return {**defaults, **(record.data if record else {})}


def owned(db, model, user_id, record_id, lock=False):
    stmt = select(model).where(model.user_id == user_id, model.id == record_id)
    item = db.scalar(stmt.with_for_update() if lock else stmt)
    if item is None:
        raise HTTPException(404, "Record not found")
    return item


def lock_user(db, user_id):
    db.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()


def latest_profile(db, user_id):
    return db.scalar(select(ProfileVersion).where(ProfileVersion.user_id == user_id)
                     .order_by(ProfileVersion.version.desc()).limit(1))


def require_profile(db, user_id):
    profile = latest_profile(db, user_id)
    if profile is None:
        raise HTTPException(409, "Approve a profile first")
    return profile


def save_profile(db, user_id, body):
    lock_user(db, user_id)
    current = db.scalar(select(Profile).where(Profile.user_id == user_id))
    version = current.version if current else 0
    if version != body.base_version:
        raise HTTPException(409, "Profile changed. Reload the latest version before saving")
    if current is None:
        current = Profile(user_id=user_id)
        db.add(current)
    current.version = version + 1
    item = ProfileVersion(user_id=user_id, version=current.version, data=body.data)
    db.add(item)
    db.flush()
    for field, model in (("skills", Skill), ("experience", Experience), ("education", Education),
                         ("projects", Project), ("certifications", Certification), ("preferences", Preference)):
        entries = body.data.get(field, [])
        if not isinstance(entries, list):
            entries = [entries]
        db.add_all(model(user_id=user_id, version_id=item.id, position=i,
                         data=entry if isinstance(entry, dict) else {"value": entry})
                   for i, entry in enumerate(entries))
    audit(db, user_id, "profile.approved", item.id)
    return item


def audit(db, user_id, action, record_id):
    db.add(AuditLog(user_id=user_id, action=action, entity_id=record_id))


def notify(db, user_id, kind, message):
    from .notification_delivery import enqueue
    row = Notification(user_id=user_id, kind=kind, message=message)
    db.add(row)
    enqueue(db, row)


def import_job(db, user_id, job, source="manual"):
    lock_user(db, user_id)
    values = job.model_dump()
    key = "\n".join(" ".join(values[k].casefold().split())
                    for k in ("company", "title", "location", "description"))
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    duplicates = [Job.fingerprint == fingerprint]
    if job.url:
        duplicates.append(Job.url == job.url)
    existing = db.scalar(select(Job).where(Job.user_id == user_id, Job.url == job.url)) if job.url else None
    if existing is None:
        existing = db.scalar(select(Job).where(Job.user_id == user_id, Job.fingerprint == fingerprint).limit(1))
    feed_board = values["details"].get("provider_board") if source not in {"manual", "email"} else None
    if feed_board:
        values["details"] = {**values["details"], "feed_status": "listed",
                             "last_seen_at": datetime.now(timezone.utc).isoformat()}
    if existing:
        # Only the owning feed may refresh a posting. Other feeds/manual imports remain distinct sources.
        if feed_board and existing.source == source and existing.url == job.url and (
                existing.details.get("provider_board") in (None, feed_board)):
            stable_fields = ("title", "description", "location", "skills")
            incoming = values["details"]
            old_details = existing.details or {}
            # A compact search result must not erase an earlier verified full description.
            if old_details.get("description_is_excerpt") is False and incoming.get("description_is_excerpt") is True:
                values["description"] = existing.description
                incoming["description_is_excerpt"] = False
                if old_details.get("description_origin"):
                    incoming["description_origin"] = old_details["description_origin"]
            # A company identity change requires manual review rather than silently reassigning a historical job.
            if existing.company != values["company"]:
                existing.details = {**old_details, "feed_status": "not_seen", "identity_conflict": True}
                return existing
            collision = db.scalar(select(Job.id).where(Job.user_id == user_id, Job.id != existing.id,
                                                        Job.fingerprint == fingerprint).limit(1))
            if collision:
                existing.details = {**old_details, "feed_status": "not_seen", "identity_conflict": True}
                return existing
            ignored = {"feed_status", "last_seen_at", "job_revision", "updated_at"}
            changed = (any(getattr(existing, k) != values[k] for k in stable_fields)
                       or {k: v for k, v in incoming.items() if k not in ignored}
                       != {k: v for k, v in old_details.items() if k not in ignored})
            if changed:
                # Freeze any older legacy record before changing its live job.
                for application in db.scalars(select(Application).where(Application.job_id == existing.id)):
                    if not application.snapshot.get("job"):
                        application.snapshot = {**application.snapshot, "job": job_data(existing)}
                incoming["job_revision"] = int(old_details.get("job_revision", 0)) + 1
                for key in ("title", "description", "location", "skills"):
                    setattr(existing, key, values[key])
                existing.fingerprint = fingerprint
                db.execute(delete(JobMatch).where(JobMatch.job_id == existing.id))
                from .memory import JobEmbedding
                db.execute(delete(JobEmbedding).where(JobEmbedding.job_id == existing.id))
                audit(db, user_id, "job.refreshed", existing.id)
            else:
                incoming["job_revision"] = old_details.get("job_revision", 0)
            existing.details = incoming
        return existing
    company = db.scalar(select(Company).where(Company.user_id == user_id, Company.name == job.company))
    if company is None:
        company = Company(user_id=user_id, name=job.company)
        db.add(company)
        db.flush()
    row = Job(user_id=user_id, fingerprint=fingerprint, company_id=company.id, source=source, **values)
    db.add(row)
    db.flush()
    audit(db, user_id, "job.imported", row.id)
    return row


def update_reviewed_job(db, user_id, job_id, body):
    lock_user(db, user_id)
    row = owned(db, Job, user_id, job_id, lock=True)
    if row.source not in {"manual", "email"}:
        raise HTTPException(409, "Only manually imported or email jobs can be edited")
    if row.details.get("job_revision", 0) != body.expected_revision:
        raise HTTPException(409, "Job changed; reload it before editing")
    if body.company.casefold() == "unspecified employer":
        raise HTTPException(422, "Verify the actual employer before saving")
    if row.source == "email" and not body.url:
        raise HTTPException(422, "Include the verified HTTPS posting URL")
    values = body.model_dump(exclude={"expected_revision", "verified_description"})
    fingerprint = hashlib.sha256("\n".join(" ".join(values[k].casefold().split())
                            for k in ("company", "title", "location", "description")).encode()).hexdigest()
    duplicates = [Job.fingerprint == fingerprint]
    if body.url:
        duplicates.append(Job.url == body.url)
    if db.scalar(select(Job.id).where(Job.user_id == user_id, Job.id != row.id, or_(*duplicates)).limit(1)):
        raise HTTPException(409, "This posting already exists")
    for application in db.scalars(select(Application).where(Application.job_id == row.id)):
        if not application.snapshot.get("job"):
            application.snapshot = {**application.snapshot, "job": job_data(row)}
    company = db.scalar(select(Company).where(Company.user_id == user_id, Company.name == body.company))
    if company is None:
        company = Company(user_id=user_id, name=body.company)
        db.add(company)
        db.flush()
    for key in ("title", "company", "description", "location", "url", "skills"):
        setattr(row, key, values[key])
    row.company_id, row.fingerprint = company.id, fingerprint
    row.details = {**row.details, "description_is_excerpt": False, "alert_review_required": False,
                   "owner_verified_description": True, "job_revision": body.expected_revision + 1}
    db.execute(delete(JobMatch).where(JobMatch.job_id == row.id))
    from .memory import JobEmbedding
    db.execute(delete(JobEmbedding).where(JobEmbedding.job_id == row.id))
    audit(db, user_id, "job.reviewed", row.id)
    db.flush()
    return row


def refresh_feed_presence(db, user_id, source, board, seen):
    """Absence from a bounded successful feed is uncertain, never proof of closure."""
    for job in db.scalars(select(Job).where(Job.user_id == user_id, Job.source == source)):
        if job.id not in seen and job.details.get("provider_board") == board:
            job.details = {**job.details, "feed_status": "not_seen"}


def job_data(job):
    return {**job.details, "id": job.id, "title": job.title, "company": job.company,
            "description": job.description, "url": job.url, "location": job.location,
            "source": job.source, "skills": job.skills}


def job_json(db, job):
    profile = latest_profile(db, job.user_id)
    match = db.scalar(select(JobMatch).where(JobMatch.job_id == job.id,
                      JobMatch.profile_version_id == profile.id)) if profile else None
    return {**job_data(job), "created_at": job.created_at, "match": match.data if match else None}


def store_match(db, user_id, job):
    from .intelligence import match_job

    lock_user(db, user_id)
    profile = require_profile(db, user_id)
    settings = settings_for(db, user_id)
    from .memory import rank_for_job
    settings["semantic_evidence_refs"] = rank_for_job(db, profile, job, settings)
    from . import mcp_client
    if mcp_client.workflow_enabled():
        try:
            result = mcp_client.workflow("match_career_job", {
                "profile": mcp_client.snapshot(profile), "job": job_data(job),
                "settings": mcp_client.model_settings(settings)})
            if (not isinstance(result.get("score"), (int, float))
                    or not 0 <= result["score"] <= 100 or not isinstance(result.get("eligibility"), dict)
                    or "label" not in result or "evidence_coverage" not in result):
                raise ValueError("Invalid match result")
            # Recheck mandatory eligibility locally; remote responses never grant submission authority.
            from .matching import _eligibility
            local = _eligibility(profile.data, job_data(job))
            result["eligibility"] = {**local, "automatic_submission_eligible": (
                local["automatic_submission_eligible"] and result["evidence_coverage"] >= 60
                and result["eligibility"].get("automatic_submission_eligible") is True)}
            if local["status"] == "fail":
                result["label"] = "Skip"
            result["execution_path"] = "mcp"
        except (ValueError, TypeError, KeyError):
            result = match_job(profile.data, job_data(job), settings)
            result["execution_path"] = "local_fallback"
    else:
        result = match_job(profile.data, job_data(job), settings)
    match = db.scalar(select(JobMatch).where(JobMatch.job_id == job.id, JobMatch.profile_version_id == profile.id))
    if match is None:
        match = JobMatch(user_id=user_id, job_id=job.id, profile_version_id=profile.id)
        db.add(match)
        if result["label"] in ("Excellent match", "Strong match"):
            notify(db, user_id, "strong_match", f"Strong match for {job.title} at {job.company}")
    match.score, match.data = result["score"], {**result, "profile_version": profile.version}
    db.flush()
    audit(db, user_id, "job.matched", job.id)
    return match


def store_resume(db, user_id, job, template="software-engineer", pages=2):
    from .intelligence import generate_resume

    lock_user(db, user_id)
    profile = require_profile(db, user_id)
    settings = settings_for(db, user_id)
    from .memory import rank_for_job
    settings["semantic_evidence_refs"] = rank_for_job(db, profile, job, settings)
    from . import mcp_client
    from .resume import validate_resume
    if mcp_client.workflow_enabled():
        try:
            result = mcp_client.workflow("generate_career_resume", {
                "profile": mcp_client.snapshot(profile), "job": job_data(job),
                "template": template, "pages": pages, "settings": mcp_client.model_settings(settings)})
            if not validate_resume(profile.data, result["text"])["valid"]:
                raise ValueError("Unsupported claims")
            if not all(key in result for key in ("sections", "cover_letter", "evidence", "validation")):
                raise ValueError("Incomplete resume")
            result["execution_path"] = "mcp"
        except (ValueError, TypeError, KeyError):
            result = generate_resume(profile.data, job_data(job), template, pages, settings=settings)
            result["execution_path"] = "local_fallback"
    else:
        result = generate_resume(profile.data, job_data(job), template, pages, settings=settings)
    result["job_revision"] = job.details.get("job_revision", 0)
    resume = Resume(user_id=user_id, job_id=job.id, profile_version_id=profile.id, template=template, data=result)
    db.add(resume)
    db.flush()
    audit(db, user_id, "resume.generated", resume.id)
    return resume


def resume_json(db, resume):
    profile = owned(db, ProfileVersion, resume.user_id, resume.profile_version_id)
    return {**resume.data, "id": resume.id, "job_id": resume.job_id, "profile_version": profile.version,
            "approved": resume.approved, "created_at": resume.created_at}


def app_event(db, app, status, message):
    app.status = status
    db.add(ApplicationEvent(application_id=app.id, user_id=app.user_id, status=status, message=message))
    audit(db, app.user_id, "application." + status, app.id)


def preserve_interview_pack(db, item):
    from uuid import uuid4
    from .models import InterviewSession
    if not item.interview or not item.interview.get("questions"):
        return
    pack = {**item.interview}
    pack.setdefault("pack_id", uuid4().hex)
    item.interview = pack
    existing = db.scalar(select(InterviewSession.id).where(
        InterviewSession.application_id == item.id, InterviewSession.user_id == item.user_id,
        InterviewSession.pack_id == pack["pack_id"]))
    if not existing:
        db.add(InterviewSession(user_id=item.user_id, application_id=item.id,
                                pack_id=pack["pack_id"], pack=pack))
        db.flush()


def application_json(db, item, detail=True):
    resume = owned(db, Resume, item.user_id, item.resume_id)
    job = owned(db, Job, item.user_id, item.job_id)
    data = {"id": item.id, "status": item.status, "job_id": item.job_id, "resume_id": resume.id,
            "job": {**(item.snapshot.get("job") or job_data(job)), "match": item.snapshot.get("match")}, "created_at": item.created_at,
            "applied_at": item.applied_at, "notes": item.notes, "evidence": item.evidence,
            "recruiter": item.snapshot.get("recruiter", ""),
             "confirmation_source": item.snapshot.get("confirmation_source", "legacy_unverified"),
             "screening_review_required": item.snapshot.get("screening_review_required", False)}
    if detail:
        from .models import InterviewSession
        sessions = db.scalars(select(InterviewSession).where(InterviewSession.application_id == item.id,
                             InterviewSession.user_id == item.user_id).order_by(InterviewSession.id.desc()).limit(100)).all()
        data["interview_sessions"] = [{"pack_id": row.pack_id, "created_at": row.created_at,
            "language": row.pack.get("language"), "count": len(row.pack.get("questions", [])),
            "profile_version": row.pack.get("profile_version")} for row in sessions]
        events = db.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id == item.id,
                            ApplicationEvent.user_id == item.user_id).order_by(ApplicationEvent.id)).all()
        attempts = db.scalars(select(InterviewAnswer).where(InterviewAnswer.application_id == item.id,
                              InterviewAnswer.user_id == item.user_id).order_by(InterviewAnswer.id)).all()
        data.update(resume=resume_json(db, resume), cover_letter=resume.data.get("cover_letter", ""),
                    screening_answers=item.snapshot.get("screening_answers", []), interview=item.interview,
                    events=[{"status": e.status, "message": e.message, "created_at": e.created_at} for e in events],
                    attempts=[{"question": a.question, "answer": a.answer, "result": a.result,
                               "created_at": a.created_at} for a in attempts])
    return data
