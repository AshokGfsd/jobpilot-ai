from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import intelligence
from .auth import current_user
from .db import get_db
from .models import Application, InterviewAnswer, Job, JobMatch, ProfileVersion, Resume, User, utcnow
from .schemas import ApplicationUpdate, InterviewInput, PracticeInput, Prepare
from .services import (app_event, application_json, audit, job_data, lock_user, notify,
                       owned, require_profile, settings_for, store_match)


router = APIRouter()
user_dep = Depends(current_user)
db_dep = Depends(get_db)
POST_SUBMISSION = {"recruiter_contacted", "interview_scheduled", "interview_completed",
                   "assessment", "rejected", "offer_received", "accepted"}
TERMINAL = {"withdrawn", "accepted", "rejected"}


@router.post("/jobs/{job_id}/applications")
def prepare(job_id: int, body: Prepare, user: User = user_dep, db: Session = db_dep):
    lock_user(db, user.id)
    job = owned(db, Job, user.id, job_id)
    existing = db.scalar(select(Application).where(Application.job_id == job.id, Application.user_id == user.id))
    if existing:
        if existing.resume_id == body.resume_id:
            return application_json(db, existing)
        if existing.status != "pending_approval" or not existing.snapshot.get("scheduled_packet"):
            raise HTTPException(409, "An application already exists for this job")
    resume = owned(db, Resume, user.id, body.resume_id)
    profile = require_profile(db, user.id)
    if resume.job_id != job.id or not resume.approved:
        raise HTTPException(409, "Approve a resume generated for this job before preparing an application")
    if profile.id != resume.profile_version_id:
        raise HTTPException(409, "Generate a resume from the latest approved profile")
    if resume.data.get("job_revision", 0) != job.details.get("job_revision", 0):
        raise HTTPException(409, "The job changed; generate a fresh resume")
    if job.details.get("feed_status") == "not_seen" or job.details.get("is_closed") is True:
        raise HTTPException(409, "The posting is no longer confirmed in the feed. Verify it first.")
    if not intelligence.validate_resume(profile.data, resume.data["text"])["valid"]:
        raise HTTPException(422, "Resume validation failed")
    match = db.scalar(select(JobMatch).where(JobMatch.job_id == job.id, JobMatch.profile_version_id == profile.id))
    if match is None:
        match = store_match(db, user.id, job)
    answers = profile.data.get("screening_answers", [])
    approved_answers = [a for a in answers if isinstance(a, dict) and a.get("approved") is True] if isinstance(answers, list) else []
    mode = settings_for(db, user.id)["application_mode"]
    status = "manual_action_required" if mode == "manual" else "pending_approval"
    if existing:
        existing.resume_id = resume.id
        existing.snapshot = {**existing.snapshot, "match": match.data, "screening_answers": approved_answers,
                             "job": job_data(job)}
        app_event(db, existing, "pending_approval", "Owner replaced the pending scheduled resume")
        db.commit()
        return application_json(db, existing)
    item = Application(user_id=user.id, job_id=job.id, resume_id=resume.id, status=status,
                       snapshot={"mode": mode, "match": match.data, "screening_answers": approved_answers,
                                 "job": job_data(job), "confirmation_source": "unverified"})
    db.add(item)
    db.flush()
    for stage, description in (("discovered", "Job imported"), ("matched", "Match attached"),
                               ("shortlisted", "Job selected for application"),
                               ("resume_generated", "Approved resume attached"),
                               (status, "Application packet prepared")):
        app_event(db, item, stage, description)
    notify(db, user.id, status, f"Application for {job.title} at {job.company} is ready for review")
    db.commit()
    return application_json(db, item)


@router.get("/applications")
def applications(user: User = user_dep, db: Session = db_dep):
    rows = db.scalars(select(Application).where(Application.user_id == user.id).order_by(Application.id.desc()))
    return [application_json(db, r, detail=False) for r in rows]


@router.get("/applications/{application_id}")
def get_application(application_id: int, user: User = user_dep, db: Session = db_dep):
    return application_json(db, owned(db, Application, user.id, application_id))


@router.post("/applications/{application_id}/approve")
def approve(application_id: int, user: User = user_dep, db: Session = db_dep):
    lock_user(db, user.id)
    item = owned(db, Application, user.id, application_id, lock=True)
    if item.status == "manual_action_required":
        return application_json(db, item)
    if item.status != "pending_approval":
        raise HTTPException(409, "Only pending applications can be approved")
    resume = owned(db, Resume, user.id, item.resume_id, lock=True)
    profile = require_profile(db, user.id)
    if item.snapshot.get("scheduled_packet") and resume.profile_version_id != profile.id:
        raise HTTPException(409, "Profile has changed; replace this packet with a resume from the latest profile")
    job = owned(db, Job, user.id, item.job_id)
    if resume.data.get("job_revision", 0) != job.details.get("job_revision", 0) or job.details.get("feed_status") == "not_seen" or job.details.get("is_closed") is True:
        raise HTTPException(409, "The job changed or is no longer confirmed. Review the posting and prepare a new resume.")
    original = owned(db, ProfileVersion, user.id, resume.profile_version_id)
    if not intelligence.validate_resume(original.data, resume.data["text"])["valid"]:
        raise HTTPException(422, "Resume validation failed")
    resume.approved = True
    app_event(db, item, "approved", "Owner approved the prepared application and attached resume")
    app_event(db, item, "manual_action_required", "Submit at the employer site and record its confirmation here")
    notify(db, user.id, "manual_action_required", "Application approved and ready for manual submission")
    db.commit()
    return application_json(db, item)


def manual_transition(item, status, evidence):
    current = item.status
    if current in TERMINAL:
        raise HTTPException(409, "This application is closed")
    if status == "withdrawn":
        return
    if current in {"manual_action_required", "submission_unverified", "submitting", "failed"}:
        if status == "applied":
            if not evidence.strip():
                raise HTTPException(422, "Record the employer confirmation or receipt reference")
            item.applied_at = utcnow()
            return
        if status in {"submission_unverified", "failed", "manual_action_required"}:
            return
    if current == "applied" or current in POST_SUBMISSION:
        if status in POST_SUBMISSION and (status != "accepted" or current == "offer_received"):
            return
    raise HTTPException(409, f"Cannot change {current} to {status}")


@router.patch("/applications/{application_id}")
def update_application(application_id: int, body: ApplicationUpdate, user: User = user_dep, db: Session = db_dep):
    item = owned(db, Application, user.id, application_id, lock=True)
    if body.evidence is not None:
        if item.snapshot.get("confirmation_source") == "provider_verified" and body.evidence != item.evidence:
            raise HTTPException(409, "Provider-verified confirmation is immutable")
        if item.applied_at and not body.evidence.strip():
            raise HTTPException(422, "Retain submission confirmation")
        item.evidence = body.evidence
    if body.notes is not None:
        item.notes = body.notes
    if body.recruiter is not None:
        item.snapshot = {**item.snapshot, "recruiter": body.recruiter}
    if body.status and body.status != item.status:
        manual_transition(item, body.status, item.evidence)
        if body.status == "applied":
            item.snapshot = {**item.snapshot, "confirmation_source": "user_reported"}
        message = ("Owner recorded employer confirmation" if body.status == "applied"
                   else "Owner updated tracking status")
        app_event(db, item, body.status, message)
        if body.status in {"applied", "interview_scheduled", "manual_action_required"}:
            notify(db, user.id, body.status, message + " · " + body.status.replace("_", " "))
    elif body.model_fields_set & {"notes", "recruiter", "evidence"}:
        app_event(db, item, item.status, "Owner updated application details")
    db.commit()
    return application_json(db, item)


@router.get("/applications/{application_id}/interview")
def interview_pack(application_id: int, user: User = user_dep, db: Session = db_dep):
    return owned(db, Application, user.id, application_id).interview


@router.post("/applications/{application_id}/interview/sessions/{pack_id}/activate")
def activate_interview_session(application_id: int, pack_id: str, user: User = user_dep, db: Session = db_dep):
    from .models import InterviewSession
    from .services import preserve_interview_pack
    item = owned(db, Application, user.id, application_id, lock=True)
    row = db.scalar(select(InterviewSession).where(InterviewSession.application_id == item.id,
                     InterviewSession.user_id == user.id, InterviewSession.pack_id == pack_id))
    if not row:
        raise HTTPException(404, "Interview session not found")
    preserve_interview_pack(db, item)
    item.interview = dict(row.pack)
    audit(db, user.id, "interview.session_activated", item.id)
    db.commit()
    return item.interview


@router.post("/applications/{application_id}/interview")
def generate_interview(application_id: int, body: InterviewInput, user: User = user_dep, db: Session = db_dep):
    item = owned(db, Application, user.id, application_id, lock=True)
    resume = owned(db, Resume, user.id, item.resume_id)
    job = owned(db, Job, user.id, item.job_id)
    current = owned(db, ProfileVersion, user.id, resume.profile_version_id)
    from uuid import uuid4
    from . import mcp_client
    settings = settings_for(db, user.id)
    if body.question_count is not None:
        settings["question_count"] = body.question_count
    selected_job = item.snapshot.get("job") or job_data(job)
    from .memory import rank_for_job
    settings["semantic_evidence_refs"] = rank_for_job(db, current, job, settings, historical_job=selected_job)
    if mcp_client.workflow_enabled():
        try:
            result = mcp_client.workflow("generate_career_interview", {
                "profile": mcp_client.snapshot(current), "job": selected_job,
                "submitted_resume": resume.data, "language": body.language,
                "settings": mcp_client.model_settings(settings)})
            questions = result.get("questions", [])
            from .interview import required_categories
            if ({q.get("category") for q in questions} != set(required_categories(body.question_count))
                    or not 5 <= len(questions) <= 15
                    or (body.question_count and len(questions) != body.question_count)):
                raise ValueError("Incomplete interview pack")
            result["execution_path"] = "mcp"
        except (ValueError, KeyError, TypeError, AttributeError):
            result = intelligence.prepare_interview(current.data, selected_job, resume.data, body.language, settings)
            result["execution_path"] = "local_fallback"
    else:
        result = intelligence.prepare_interview(current.data, selected_job, resume.data, body.language, settings)
    from .services import preserve_interview_pack
    preserve_interview_pack(db, item)
    item.interview = {**result, "profile_version": current.version, "resume_id": resume.id,
                      "pack_id": uuid4().hex}
    preserve_interview_pack(db, item)
    audit(db, user.id, "interview.generated", item.id)
    db.commit()
    return item.interview


@router.post("/applications/{application_id}/practice")
def practice(application_id: int, body: PracticeInput, user: User = user_dep, db: Session = db_dep):
    item = owned(db, Application, user.id, application_id, lock=True)
    questions = (item.interview or {}).get("questions", [])
    if body.pack_id and body.pack_id != (item.interview or {}).get("pack_id"):
        raise HTTPException(409, "Practice set changed; reload the current questions")
    if body.question_index >= len(questions):
        raise HTTPException(422, "Select a question from the generated practice set")
    question = questions[body.question_index]
    result = intelligence.evaluate_practice(question, body.answer, body.language, settings_for(db, user.id))
    record = InterviewAnswer(user_id=user.id, application_id=item.id, question=question["question"],
                             answer=body.answer, result={**result, "pack_id": (item.interview or {}).get("pack_id")})
    db.add(record)
    audit(db, user.id, "practice.evaluated", item.id)
    db.commit()
    return result
