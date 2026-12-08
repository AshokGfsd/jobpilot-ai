import os
from email import policy
from email.parser import Parser
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile
from pydantic import Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import intelligence
from .auth import current_user
from .db import get_db
from .evidence import SECTIONS, profile_evidence
from .models import (Application, AuditLog, InterviewAnswer, Job, JobMatch, Notification, ProfileDocument,
                     ProfileVersion, Resume, Setting, User)
from .schemas import Erase, Input, JobInput, ProfileInput, RawEmail, ResumeInput, ResumeUpdate, ReviewedJobInput, RewriteApproval
from .services import (DEFAULT_WEIGHTS, application_json, audit, import_job, job_json, latest_profile, update_reviewed_job,
                       lock_user, owned, resume_json, save_profile, settings_for, store_match, store_resume)

router = APIRouter()
user_dep = Depends(current_user)
db_dep = Depends(get_db)


@router.get("/profile")
def profile(user: User = user_dep, db: Session = db_dep):
    current = latest_profile(db, user.id)
    return {"version": current.version, "data": current.data} if current else {"version": 0, "data": {}}


@router.put("/profile")
def approve_profile(body: ProfileInput, user: User = user_dep, db: Session = db_dep):
    row = save_profile(db, user.id, body)
    db.commit()
    return {"version": row.version, "data": row.data}


@router.get("/profile/versions")
def versions(user: User = user_dep, db: Session = db_dep):
    rows = db.scalars(select(ProfileVersion).where(ProfileVersion.user_id == user.id)
                      .order_by(ProfileVersion.version.desc()))
    return [{"version": r.version, "created_at": r.created_at} for r in rows]


@router.get("/profile/versions/{version}")
def version(version: int, user: User = user_dep, db: Session = db_dep):
    row = db.scalar(select(ProfileVersion).where(ProfileVersion.user_id == user.id, ProfileVersion.version == version))
    if row is None:
        raise HTTPException(404, "Unknown profile version")
    return {"version": row.version, "data": row.data, "created_at": row.created_at}


@router.post("/profile/import")
def import_document(file: UploadFile, user: User = user_dep, db: Session = db_dep):
    name = Path((file.filename or "resume").replace("\\", "/")).name[:240]
    content = file.file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(413, "Upload a file of 5 MiB or smaller")
    result = intelligence.parse_resume(name, content)
    row = ProfileDocument(user_id=user.id, filename=name, excerpt=result["text"])
    db.add(row)
    db.commit()
    return {**result, "filename": name, "document_id": row.id}


@router.get("/profile/export")
def export_profile(user: User = user_dep, db: Session = db_dep):
    def rows(model):
        return db.scalars(select(model).where(model.user_id == user.id).order_by(model.id))
    return {"versions": [{"version": v.version, "data": v.data, "created_at": v.created_at} for v in rows(ProfileVersion)],
            "documents": [{"filename": d.filename, "text": d.excerpt} for d in rows(ProfileDocument)],
            "jobs": [job_json(db, j) for j in rows(Job)], "resumes": [resume_json(db, r) for r in rows(Resume)],
            "applications": [application_json(db, a) for a in rows(Application)], "settings": settings_for(db, user.id)}


@router.delete("/profile")
def delete_profile(body: Erase, response: Response, user: User = user_dep, db: Session = db_dep):
    lock_user(db, user.id)
    db.delete(user)
    db.commit()
    response.delete_cookie("jobpilot_session", path="/")
    response.delete_cookie("csrf_token", path="/")
    return {"deleted": True}


@router.get("/jobs")
def jobs(user: User = user_dep, db: Session = db_dep):
    return [job_json(db, j) for j in db.scalars(select(Job).where(Job.user_id == user.id).order_by(Job.id.desc()))]


@router.post("/jobs")
def add_job(body: JobInput, user: User = user_dep, db: Session = db_dep):
    item = import_job(db, user.id, body)
    db.commit()
    return job_json(db, item)


@router.post("/jobs/email")
def import_email(body: RawEmail, user: User = user_dep, db: Session = db_dep):
    email = Parser(policy=policy.default).parsestr(body.raw_email)
    plain = email.get_body(preferencelist=("plain",))
    text = plain.get_content().strip() if plain else ""
    subject = str(email.get("Subject", "")).strip()
    if not text or not subject:
        raise HTTPException(422, "Paste an email with a Subject header and a plain-text job description")
    # An alert sender can be an aggregator, so do not infer the employer from the From header.
    item = import_job(db, user.id, JobInput(title=subject[:300], company="Unspecified employer", description=text),
                      source="email")
    db.commit()
    return job_json(db, item)


@router.get("/jobs/{job_id}")
def get_job(job_id: int, user: User = user_dep, db: Session = db_dep):
    return job_json(db, owned(db, Job, user.id, job_id))


@router.put("/jobs/{job_id}")
def review_job(job_id: int, body: ReviewedJobInput, user: User = user_dep, db: Session = db_dep):
    row = update_reviewed_job(db, user.id, job_id, body)
    db.commit()
    return job_json(db, row)


@router.post("/jobs/{job_id}/match")
def match(job_id: int, user: User = user_dep, db: Session = db_dep):
    row = store_match(db, user.id, owned(db, Job, user.id, job_id))
    db.commit()
    return row.data


@router.post("/jobs/{job_id}/resumes")
def make_resume(job_id: int, body: ResumeInput, user: User = user_dep, db: Session = db_dep):
    row = store_resume(db, user.id, owned(db, Job, user.id, job_id), body.template, body.pages)
    db.commit()
    return resume_json(db, row)


@router.get("/resumes")
def resumes(user: User = user_dep, db: Session = db_dep):
    return [resume_json(db, r) for r in db.scalars(select(Resume).where(Resume.user_id == user.id)
                                                    .order_by(Resume.id.desc()))]


@router.get("/resumes/{resume_id}")
def get_resume(resume_id: int, user: User = user_dep, db: Session = db_dep):
    return resume_json(db, owned(db, Resume, user.id, resume_id))


@router.post("/resumes/{resume_id}/rewrite-suggestions")
def rewrite_suggestions(resume_id: int, user: User = user_dep, db: Session = db_dep):
    from .resume import suggest_rewrites
    from .services import job_data
    row = owned(db, Resume, user.id, resume_id)
    profile = owned(db, ProfileVersion, user.id, row.profile_version_id)
    job = owned(db, Job, user.id, row.job_id)
    if profile.id != latest_profile(db, user.id).id:
        raise HTTPException(409, "Generate a resume from the latest profile first")
    return {"suggestions": suggest_rewrites(profile.data, job_data(job), settings_for(db, user.id)),
            "requires_review": True}


@router.post("/resumes/{resume_id}/approve-rewrite")
def approve_rewrite(resume_id: int, body: RewriteApproval, user: User = user_dep, db: Session = db_dep):
    from .resume import REWRITE_SECTIONS, reviewed_rewrites
    from .evidence import clean
    lock_user(db, user.id)
    row = owned(db, Resume, user.id, resume_id)
    profile = latest_profile(db, user.id)
    if not profile or profile.id != row.profile_version_id:
        raise HTTPException(409, "Profile changed; generate a fresh resume")
    source = next((r for r in profile_evidence(profile.data) if r["ref"] == body.ref), None)
    if not source or source["section"] not in REWRITE_SECTIONS or source["text"] != body.source:
        raise HTTPException(422, "The exact source evidence must match")
    existing = profile.data.get("approved_resume_rewrites", [])
    existing = [v for v in existing if isinstance(v, dict) and v.get("ref") != body.ref] if isinstance(existing, list) else []
    candidate = {"ref": body.ref, "source": body.source, "text": clean(body.text), "approved": True}
    data = {**profile.data, "approved_resume_rewrites": [*existing, candidate]}
    if body.ref not in reviewed_rewrites(data):
        raise HTTPException(422, "Invalid reviewed wording")
    save_profile(db, user.id, ProfileInput(data=data, base_version=profile.version))
    job = owned(db, Job, user.id, row.job_id)
    new = store_resume(db, user.id, job, row.template, row.data.get("pages", 2))
    audit(db, user.id, "resume.rewrite_reviewed", new.id)
    db.commit()
    return resume_json(db, new)


@router.patch("/resumes/{resume_id}")
def edit_resume(resume_id: int, body: ResumeUpdate, user: User = user_dep, db: Session = db_dep):
    lock_user(db, user.id)
    row = owned(db, Resume, user.id, resume_id, lock=True)
    attached = db.scalar(select(Application).where(Application.resume_id == row.id))
    if attached and not (attached.status == "pending_approval" and attached.snapshot.get("scheduled_packet")):
        raise HTTPException(409, "This resume is attached to an application. Generate a new version to edit")
    profile = owned(db, ProfileVersion, user.id, row.profile_version_id)
    text = body.text if body.text is not None else row.data["text"]
    result = intelligence.validate_resume(profile.data, text)
    if not result["valid"]:
        raise HTTPException(422, detail=result)
    if body.text is not None and body.text != row.data["text"]:
        # Rebuild displayed sections and evidence from the edited lines.
        sections = []
        headings = set(SECTIONS)
        for line in text.splitlines():
            stripped = line.strip()
            if stripped in headings:
                sections.append({"heading": stripped, "lines": []})
            elif stripped and sections:
                sections[-1]["lines"].append(stripped)
        by_pair = {}
        from .resume import resume_evidence
        for item in resume_evidence(profile.data):
            by_pair.setdefault((item["section"], item["text"]), item)
        evidence = []
        seen_pairs = set()
        for sec in sections:
            heading = sec["heading"]
            for line in sec["lines"]:
                pair = (heading, line)
                if pair not in seen_pairs and pair in by_pair:
                    seen_pairs.add(pair)
                    evidence.append(by_pair[pair])
        row.data = {**row.data, "text": text, "sections": sections,
                    "evidence": evidence,
                    "validation": result, "keyword_coverage": None}
        row.approved = False
    if body.approved is not None:
        row.approved = body.approved
    audit(db, user.id, "resume.updated", row.id)
    db.commit()
    return resume_json(db, row)


@router.get("/resumes/{resume_id}/download")
def download(resume_id: int, format: Literal["txt", "docx", "pdf"] = "pdf", user: User = user_dep, db: Session = db_dep):
    row = owned(db, Resume, user.id, resume_id)
    formats = {"txt": "text/plain", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               "pdf": "application/pdf"}
    try:
        data = intelligence.export_resume(row.data, format)
    except (OSError, ImportError):
        raise HTTPException(503, "The selected export engine is unavailable") from None
    return Response(data, media_type=formats[format], headers={
        "Content-Disposition": f'attachment; filename="resume-{resume_id}.{format}"'})


@router.get("/skill-gaps")
def skill_gaps(user: User = user_dep, db: Session = db_dep):
    profile = latest_profile(db, user.id)
    matches = [] if not profile else list(db.scalars(select(JobMatch.data).where(JobMatch.user_id == user.id,
                                                        JobMatch.profile_version_id == profile.id)))
    return {"roadmap": intelligence.skill_roadmap(matches)}


class SettingsPatch(Input):
    ollama_model: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.:/_-]{0,126}$")
    ollama_embedding_model: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.:/_-]{0,126}$")
    scoring_weights: dict[str, int] | None = None
    use_models: bool | None = None
    minimum_score: int | None = Field(default=None, ge=0, le=100)
    daily_limit: int | None = Field(default=None, ge=0, le=100)
    application_mode: Literal["manual", "approval", "automatic"] | None = None
    language: Literal["en", "ta", "tanglish"] | None = None

    @field_validator("ollama_model", "ollama_embedding_model")
    @classmethod
    def local_model_only(cls, value):
        if value is not None and value.casefold().endswith(("-cloud", ":cloud")):
            raise ValueError("Choose a locally installed model")
        return value

    @field_validator("scoring_weights")
    @classmethod
    def check_weights(cls, value):
        if value is not None and (set(value) != set(DEFAULT_WEIGHTS) or min(value.values()) < 0
                                  or sum(value.values()) != 100):
            raise ValueError("Supply all seven weights totaling 100")
        return value


@router.get("/models")
def models(user: User = user_dep, db: Session = db_dep):
    available = intelligence.available_models()
    settings = settings_for(db, user.id)
    return {
        "models": available,
        "ollama_model": settings["ollama_model"],
        "ollama_embedding_model": settings["ollama_embedding_model"],
    }


@router.get("/settings")
def get_settings(user: User = user_dep, db: Session = db_dep):
    return settings_for(db, user.id)


@router.patch("/settings")
def patch_settings(body: SettingsPatch, user: User = user_dep, db: Session = db_dep):
    lock_user(db, user.id)
    row = db.scalar(select(Setting).where(Setting.user_id == user.id))
    if row is None:
        row = Setting(user_id=user.id, data={})
        db.add(row)
    row.data = {**row.data, **body.model_dump(exclude_none=True)}
    db.commit()
    return settings_for(db, user.id)


@router.get("/notifications")
def notifications(user: User = user_dep, db: Session = db_dep):
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()))
    return [{"id": r.id, "kind": r.kind, "message": r.message, "is_read": r.is_read, "created_at": r.created_at} for r in rows]


@router.post("/notifications/{notification_id}/read")
def read_notification(notification_id: int, user: User = user_dep, db: Session = db_dep):
    row = owned(db, Notification, user.id, notification_id)
    row.is_read = True
    db.commit()
    return {"is_read": True}


@router.get("/activity")
def activity(user: User = user_dep, db: Session = db_dep):
    rows = db.scalars(select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.id.desc()).limit(200))
    return [{"id": r.id, "action": r.action, "entity_id": r.entity_id, "created_at": r.created_at} for r in rows]


@router.get("/overview")
def overview(user: User = user_dep, db: Session = db_dep):
    def count(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id, *where))
    profile = latest_profile(db, user.id)
    strong = 0
    if profile:
        for match, job in db.execute(select(JobMatch, Job).join(Job, JobMatch.job_id == Job.id).where(
                JobMatch.user_id == user.id, Job.user_id == user.id,
                JobMatch.profile_version_id == profile.id, JobMatch.score >= 80)):
            if (match.data.get("label") in {"Excellent match", "Strong match"}
                    and match.data.get("evidence_coverage", 0) >= 60
                    and (match.data.get("eligibility") or {}).get("status") != "fail"
                    and job.details.get("feed_status") != "not_seen" and job.details.get("is_closed") is not True):
                strong += 1
    from .models import ApplicationEvent
    event_counts = dict(db.execute(select(ApplicationEvent.status, func.count(func.distinct(ApplicationEvent.application_id)))
                                   .where(ApplicationEvent.user_id == user.id).group_by(ApplicationEvent.status)).all())
    total = count(Application, Application.applied_at.is_not(None))
    interviewed = event_counts.get("interview_scheduled", 0)
    return {"discovered": count(Job), "strong_matches": strong, "resumes": count(Resume),
            "pending": count(Application, Application.status == "pending_approval"), "total": total,
            "interviews": interviewed, "rejections": event_counts.get("rejected", 0), "offers": event_counts.get("offer_received", 0),
            "conversion": round(100 * interviewed / total, 1) if total else 0}
