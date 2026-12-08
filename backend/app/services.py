"""User-scoped database operations. The caller commits the whole workflow."""
import hashlib
import os

from fastapi import HTTPException
from sqlalchemy import or_, select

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
    db.add(Notification(user_id=user_id, kind=kind, message=message))


def import_job(db, user_id, job, source="manual"):
    lock_user(db, user_id)
    values = job.model_dump()
    key = "\n".join(" ".join(values[k].casefold().split())
                    for k in ("company", "title", "location", "description"))
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    duplicates = [Job.fingerprint == fingerprint]
    if job.url:
        duplicates.append(Job.url == job.url)
    existing = db.scalar(select(Job).where(Job.user_id == user_id, or_(*duplicates)))
    if existing:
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
    result = match_job(profile.data, job_data(job), settings_for(db, user_id))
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

    profile = require_profile(db, user_id)
    result = generate_resume(profile.data, job_data(job), template, pages)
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
