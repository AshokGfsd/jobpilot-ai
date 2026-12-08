"""Tests for semantic memory, automation controls, worker tasks, and mock-transport SubmissionAdapter."""
import secrets
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app import intelligence, memory, providers, worker
from app.auth import _attempts
from app.db import Base, get_db
from app.main import app
from app.models import (Application, ApplicationEvent, AuditLog, Job, JobMatch, Notification,
                        Profile, ProfileEmbedding, ProfileVersion, Resume, User)
from app.operations import AutomationRule, AutomationRun, Provider
from app.schemas import JobInput
from app.services import import_job


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'memory_worker.sqlite').as_posix()}")

    @event.listens_for(engine, "connect")
    def set_fk(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)

    def database():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = database
    monkeypatch.setattr(worker, "SessionLocal", sessions)
    password = secrets.token_urlsafe(18)
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("JOBPILOT_PASSWORD", password)
    monkeypatch.setenv("COOKIE_SECURE", "true")
    _attempts.clear()
    with TestClient(app, base_url="https://testserver") as client:
        yield client, sessions, password
    app.dependency_overrides.pop(get_db)
    engine.dispose()


def login(client, password):
    response = client.post("/api/auth/login", json={"password": password})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = client.cookies["csrf_token"]


def basis(index: int, dim: int = 1024) -> list[float]:
    vec = [0.0] * dim
    vec[index] = 1.0
    return vec


PROFILE = {
    "name": "Karthik Subramanian",
    "skills": ["Python", "Docker"],
    "work_authorization": ["India"],
    "licenses": ["BTech"],
    "projects": [{"name": "QueueEngine", "description": "Built a Python worker queue."}],
    "screening_answers": [
        {"question": "Authorized to work in India?", "answer": "Yes", "approved": True},
        {"question": "Years of Python experience?", "answer": "5 years", "approved": True},
    ],
}

ELIGIBLE_JOB = {
    "title": "Senior Python Engineer",
    "company": "Acme Labs",
    "location": "Bengaluru",
    "description": "Build Python backend services and queues.",
    "skills": ["Python"],
    "url": "https://boards.greenhouse.io/acme/jobs/1",
    "details": {
        "required_work_authorization": ["India"],
        "required_license": ["BTech"],
        "screening_questions": ["Authorized to work in India?", "Years of Python experience?"],
    },
}


# ---------------------------------------------------------------------------
# Memory tests
# ---------------------------------------------------------------------------


def test_memory_index_search_version_bump_and_dimension_checks(env, monkeypatch):
    client, sessions, password = env
    assert client.get("/api/memory").status_code == 401
    assert client.post("/api/memory/index").status_code == 401
    login(client, password)

    assert client.post("/api/memory/index").status_code == 409
    initial = client.get("/api/memory")
    assert initial.status_code == 200
    assert initial.json() == {"profile_version": None, "items": [], "status": "index_required"}

    assert client.put("/api/profile", json={"base_version": 0, "data": PROFILE}).status_code == 200

    # Wrong embedding dimension (512 instead of 1024) -> 422
    monkeypatch.setattr(memory, "embed_texts", lambda texts, _s: [basis(0, 512) for _ in texts])
    assert client.post("/api/memory/index").status_code == 422

    # Model outage -> 503
    def outage(_texts, _s):
        raise memory.IntelligenceUnavailable("Ollama embed offline")

    monkeypatch.setattr(memory, "embed_texts", outage)
    assert client.post("/api/memory/index").status_code == 503

    # Valid 1024-dim indexing & search
    def fake_embed(texts, _settings):
        vectors = []
        for t in texts:
            if "Python" in t:
                vectors.append(basis(0))
            elif "Docker" in t:
                vectors.append(basis(1))
            else:
                vectors.append(basis(2))
        return vectors

    monkeypatch.setattr(memory, "embed_texts", fake_embed)
    indexed = client.post("/api/memory/index")
    assert indexed.status_code == 200
    assert indexed.json()["profile_version"] == 1
    assert indexed.json()["count"] >= 3

    listed = client.get("/api/memory")
    assert listed.status_code == 200
    assert listed.json()["status"] == "ready"
    assert listed.json()["profile_version"] == 1
    assert all(item["score"] is None for item in listed.json()["items"])

    searched = client.get("/api/memory", params={"q": "Python"})
    assert searched.status_code == 200
    assert searched.json()["status"] == "ready"
    assert "Python" in searched.json()["items"][0]["text"]
    assert searched.json()["items"][0]["score"] == 1.0

    # Profile version bump invalidates semantic memory index until rebuilt
    assert client.put(
        "/api/profile",
        json={"base_version": 1, "data": {**PROFILE, "skills": [*PROFILE["skills"], "Rust"]}},
    ).status_code == 200
    stale = client.get("/api/memory")
    assert stale.status_code == 200
    assert stale.json() == {"profile_version": 2, "items": [], "status": "index_required"}

    assert client.post("/api/memory/index").status_code == 200
    assert client.get("/api/memory").json()["status"] == "ready"

    # Changing embedding model also marks index_required
    assert client.patch("/api/settings", json={"ollama_embedding_model": "nomic-embed-text"}).status_code == 200
    assert client.get("/api/memory").json()["status"] == "index_required"

    # Tenant isolation check
    with sessions() as db:
        other = User(name="Foreign", password_hash="unused")
        db.add(other)
        db.flush()
        owner = db.scalar(select(User).where(User.name == "Owner"))
        assert db.scalar(select(ProfileEmbedding).where(ProfileEmbedding.user_id == other.id)) is None
        assert db.scalar(select(ProfileEmbedding).where(ProfileEmbedding.user_id == owner.id)) is not None


# ---------------------------------------------------------------------------
# Automation API tests
# ---------------------------------------------------------------------------


def test_automation_rules_controls_cancellation_and_retry_guards(env):
    client, sessions, password = env
    assert client.get("/api/automation").status_code == 401
    login(client, password)
    assert client.post("/api/automation/start", headers={"X-CSRF-Token": "invalid"}).status_code == 403

    status = client.get("/api/automation")
    assert status.status_code == 200
    assert status.json()["state"] == "stopped"

    # Rules validation
    assert client.put("/api/automation/rules", json={"providers": ["LinkedIn"]}).status_code == 422
    assert client.put("/api/automation/rules", json={"timezone": "Mars/Olympus"}).status_code == 422
    assert client.put("/api/automation/rules", json={"start_hour": 18, "end_hour": 9}).status_code == 422
    assert client.put("/api/automation/rules", json={"unexpected": True}).status_code == 422
    assert client.put("/api/automation/rules", json={"resume_template": "unknown-template"}).status_code == 422
    assert client.put("/api/automation/rules", json={"resume_template": "custom"}).status_code == 200

    valid_rules = {
        "interval_hours": 4,
        "providers": ["Greenhouse", "Greenhouse", "Lever"],
        "minimum_score": 80,
        "daily_limit": 3,
        "mode": "automatic",
        "timezone": "Asia/Kolkata",
        "start_hour": 8,
        "end_hour": 20,
        "actions": ["discovery", "matching"],
        "company_blacklist": ["SpamCorp"],
        "title_blacklist": ["Intern"],
        "preferred_roles": ["Engineer"],
        "preferred_locations": ["Bengaluru", "Remote"],
        "resume_template": "backend",
    }
    saved = client.put("/api/automation/rules", json=valid_rules)
    assert saved.status_code == 200
    assert saved.json()["providers"] == ["Greenhouse", "Lever"]

    # Controls & cancellation
    assert client.post("/api/automation/unknown").status_code == 404
    assert client.post("/api/automation/start").json()["state"] == "running"
    assert client.get("/api/automation").json()["next_run"] is not None

    run1 = client.post("/api/automation/matching")
    assert run1.status_code == 200 and run1.json()["status"] == "queued"
    # Idempotent queuing while queued/running
    assert client.post("/api/automation/matching").json()["id"] == run1.json()["id"]

    assert client.post("/api/automation/pause").json()["state"] == "paused"
    assert client.get("/api/automation").json()["next_run"] is None
    paused_run = client.post("/api/automation/resumes")
    assert paused_run.status_code == 409
    assert paused_run.json()["detail"] == "Resume or start automation before requesting a run"

    assert client.post("/api/automation/start").json()["state"] == "running"
    assert client.get("/api/automation").json()["next_run"] is not None
    run2 = client.post("/api/automation/discovery").json()
    with sessions.begin() as db:
        r2 = db.get(AutomationRun, run2["id"])
        r2.status = "running"

    assert client.post("/api/automation/stop").json()["state"] == "stopped"
    assert client.get("/api/automation").json()["next_run"] is None
    with sessions() as db:
        assert db.get(AutomationRun, run1.json()["id"]).status == "cancelled"
        assert db.get(AutomationRun, run2["id"]).status == "cancelled"

    assert client.post("/api/automation/start").json()["state"] == "running"
    assert client.get("/api/automation").json()["next_run"] is not None
    run3 = client.post("/api/automation/resumes").json()
    assert client.post("/api/automation/emergency-stop").json()["state"] == "emergency-stop"
    assert client.get("/api/automation").json()["next_run"] is None
    estop_run = client.post("/api/automation/matching")
    assert estop_run.status_code == 409
    assert estop_run.json()["detail"] == "Resume or start automation before requesting a run"
    with sessions() as db:
        assert db.get(AutomationRun, run3["id"]).status == "cancelled"

    # Retry guards
    with sessions.begin() as db:
        owner = db.scalar(select(User).where(User.name == "Owner"))
        other = User(name="OtherUser", password_hash="unused")
        db.add(other)
        db.flush()
        foreign_run = AutomationRun(user_id=other.id, action="discovery", status="failed")
        failed_app_run = AutomationRun(user_id=owner.id, action="applications", status="failed")
        failed_disc_run = AutomationRun(user_id=owner.id, action="discovery", status="failed")
        completed_run = AutomationRun(user_id=owner.id, action="matching", status="completed")
        db.add_all([foreign_run, failed_app_run, failed_disc_run, completed_run])
        db.flush()
        foreign_id, app_id, disc_id, done_id = foreign_run.id, failed_app_run.id, failed_disc_run.id, completed_run.id

    assert client.post(f"/api/automation/retry/{foreign_id}").status_code == 404
    assert client.post(f"/api/automation/retry/{disc_id}").status_code == 409  # emergency-stop
    assert client.post("/api/automation/pause").status_code == 200
    assert client.post(f"/api/automation/retry/{disc_id}").status_code == 409  # paused
    assert client.post("/api/automation/start").status_code == 200
    assert client.post(f"/api/automation/retry/{done_id}").status_code == 409  # not failed
    assert client.post(f"/api/automation/retry/{app_id}").status_code == 409  # applications never retried
    retried = client.post(f"/api/automation/retry/{disc_id}")
    assert retried.status_code == 200
    assert retried.json()["id"] != disc_id


# ---------------------------------------------------------------------------
# Worker tests: job_selected, tick, discovery error, interviews, applications
# ---------------------------------------------------------------------------


def test_job_selected_tick_discovery_error_and_interviews(env, monkeypatch):
    client, sessions, password = env
    login(client, password)
    assert client.patch("/api/settings", json={"use_models": False, "language": "ta"}).status_code == 200
    assert client.put("/api/profile", json={"base_version": 0, "data": PROFILE}).status_code == 200
    assert client.put("/api/providers/Greenhouse", json={"board": "broken-board"}).status_code == 200

    cfg = worker.Rules(
        company_blacklist=["BadCo"],
        title_blacklist=["Intern"],
        preferred_roles=["Python", "Backend"],
        preferred_locations=["Bengaluru", "Remote"],
        timezone="UTC",
        start_hour=9,
        end_hour=17,
        interval_hours=6,
        providers=["Greenhouse"],
        actions=["discovery", "matching"],
    )
    assert worker.job_selected(Job(company="GoodCo", title="Python Engineer", location="Remote"), cfg) is True
    assert worker.job_selected(Job(company="BadCo", title="Python Engineer", location="Remote"), cfg) is False
    assert worker.job_selected(Job(company="GoodCo", title="Python Intern", location="Remote"), cfg) is False
    assert worker.job_selected(Job(company="GoodCo", title="Sales Lead", location="Remote"), cfg) is False
    assert worker.job_selected(Job(company="GoodCo", title="Python Engineer", location="Austin"), cfg) is False

    # tick(): stale runs, outside working hours, inside working hours, and delay(uid) without adapter
    dispatched = []
    monkeypatch.setattr(worker.advance, "delay", lambda uid: dispatched.append(uid))
    inside_now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    outside_now = datetime(2026, 12, 7, 22, 0, tzinfo=timezone.utc)

    with sessions.begin() as db:
        owner = db.scalar(select(User).where(User.name == "Owner"))
        uid = owner.id
        stale_run = AutomationRun(
            user_id=uid,
            action="matching",
            status="running",
            updated_at=inside_now - timedelta(minutes=45),
        )
        rule = AutomationRule(
            user_id=uid,
            state="running",
            rules=cfg.model_dump(),
            next_run=outside_now - timedelta(minutes=1),
        )
        db.add_all([stale_run, rule])
        db.flush()
        stale_id = stale_run.id

    monkeypatch.setattr(worker, "utcnow", lambda: outside_now)
    worker.tick()
    with sessions() as db:
        assert db.get(AutomationRun, stale_id).status == "failed"
        assert db.scalar(select(AutomationRun).where(AutomationRun.status == "queued")) is None
        rule = db.scalar(select(AutomationRule).where(AutomationRule.user_id == uid))
        assert rule.next_run.replace(tzinfo=timezone.utc) == outside_now + timedelta(minutes=5)
        rule_next = inside_now - timedelta(minutes=1)

    with sessions.begin() as db:
        rule = db.scalar(select(AutomationRule).where(AutomationRule.user_id == uid))
        rule.next_run = rule_next
    monkeypatch.setattr(worker, "utcnow", lambda: inside_now)
    worker.tick()
    assert dispatched == [uid]
    with sessions() as db:
        queued = db.scalars(select(AutomationRun).where(AutomationRun.user_id == uid, AutomationRun.status == "queued")).all()
        assert {r.action for r in queued} == {"discovery", "matching"}

    # Discovery failure persists Provider.error in recovery transaction
    real_client = httpx.Client
    bad_transport = httpx.MockTransport(lambda _req: httpx.Response(500))
    monkeypatch.setattr(providers.httpx, "Client", lambda **_kw: real_client(transport=bad_transport))
    worker.advance(uid)
    with sessions() as db:
        prov = db.scalar(select(Provider).where(Provider.user_id == uid, Provider.name == "Greenhouse"))
        assert prov.error == "Sync failed. Check the board identifier and provider availability."
        failed = db.scalar(
            select(AutomationRun).where(AutomationRun.user_id == uid, AutomationRun.action == "discovery")
        )
        assert failed.status == "failed"
        assert db.scalar(select(Notification).where(Notification.user_id == uid, Notification.kind == "automation_failed"))

    # Worker interviews: passes language from settings, persists profile_version & resume_id, records audit log
    with sessions.begin() as db:
        # Cancel leftover queued matching run so interviews run runs cleanly
        for r in db.scalars(select(AutomationRun).where(AutomationRun.user_id == uid, AutomationRun.status == "queued")):
            r.status = "cancelled"
        job = import_job(db, uid, JobInput(**ELIGIBLE_JOB), source="Greenhouse")
        profile = db.scalar(select(ProfileVersion).where(ProfileVersion.user_id == uid))
        resume = Resume(
            user_id=uid,
            job_id=job.id,
            profile_version_id=profile.id,
            template="backend",
            data={"text": "Skills\nPython", "sections": [{"heading": "Skills", "lines": ["Python"]}], "evidence": []},
            approved=True,
        )
        db.add(resume)
        db.flush()
        applied_app = Application(
            user_id=uid,
            job_id=job.id,
            resume_id=resume.id,
            status="applied",
            evidence="REC-1",
            snapshot={},
            applied_at=inside_now,
        )
        db.add(applied_app)
        db.flush()
        app_id = applied_app.id
        db.add(AutomationRun(user_id=uid, action="interviews", status="queued"))

    seen_languages = []

    def fake_prepare_interview(prof, jb, res, language="en", settings=None):
        seen_languages.append(language)
        return {"questions": [{"category": "technical", "question": "Describe QueueEngine"}], "study_plan": ["Review"]}

    monkeypatch.setattr(intelligence, "prepare_interview", fake_prepare_interview)
    worker.advance(uid)
    assert seen_languages == ["ta"]
    with sessions() as db:
        updated_app = db.get(Application, app_id)
        assert updated_app.interview["profile_version"] == 1
        assert updated_app.interview["resume_id"] is not None
        assert updated_app.interview["questions"][0]["question"] == "Describe QueueEngine"
        assert db.scalar(
            select(AuditLog).where(
                AuditLog.user_id == uid,
                AuditLog.action == "interview.generated",
                AuditLog.entity_id == app_id,
            )
        ) is not None


# ---------------------------------------------------------------------------
# Automatic submission pipeline & MockTransport SubmissionAdapter tests
# ---------------------------------------------------------------------------


def _seed_automatic_workspace(sessions, now, *, job_overrides=None, profile_overrides=None,
                              rule_overrides=None, match_score=92, match_eligible=True,
                              resume_approved=True, resume_text=None):
    with sessions.begin() as db:
        owner = db.scalar(select(User).where(User.name == "Owner"))
        uid = owner.id
        profile_data = {**PROFILE, **(profile_overrides or {})}
        existing_profile = db.scalar(select(Profile).where(Profile.user_id == uid))
        next_ver = (existing_profile.version + 1) if existing_profile else 1
        if existing_profile is None:
            existing_profile = Profile(user_id=uid, version=next_ver)
            db.add(existing_profile)
        else:
            existing_profile.version = next_ver
        pv = ProfileVersion(user_id=uid, version=next_ver, data=profile_data)
        db.add(pv)
        db.flush()

        job_payload = {**ELIGIBLE_JOB, **(job_overrides or {})}
        job = import_job(db, uid, JobInput(**job_payload), source="Greenhouse")

        match = JobMatch(
            user_id=uid,
            job_id=job.id,
            profile_version_id=pv.id,
            score=match_score,
            data={
                "score": match_score,
                "evidence_coverage": 100,
                "eligibility": {"status": "pass" if match_eligible else "fail",
                                "automatic_submission_eligible": match_eligible},
            },
        )
        db.add(match)

        text = resume_text if resume_text is not None else "Skills\nPython\n\nProjects\nQueueEngine · Built a Python worker queue."
        resume = Resume(
            user_id=uid,
            job_id=job.id,
            profile_version_id=pv.id,
            template="backend",
            data={"text": text, "sections": [{"heading": "Skills", "lines": ["Python"]}], "evidence": []},
            approved=resume_approved,
        )
        db.add(resume)

        base_rules = worker.Rules(
            mode="automatic",
            timezone="Asia/Kolkata",
            start_hour=0,
            end_hour=24,
            minimum_score=85,
            daily_limit=5,
            preferred_roles=["Python"],
            preferred_locations=["Bengaluru", "Remote"],
        ).model_dump()
        base_rules.update(rule_overrides or {})
        rule = db.scalar(select(AutomationRule).where(AutomationRule.user_id == uid))
        if rule is None:
            rule = AutomationRule(user_id=uid, state="running", rules=base_rules, next_run=now)
            db.add(rule)
        else:
            rule.state = "running"
            rule.rules = base_rules
            rule.next_run = now
        db.add(AutomationRun(user_id=uid, action="applications", status="queued"))
        db.flush()
        return uid, job.id, pv.id, resume.id


class MockTransportAdapter:
    """MockTransport-backed SubmissionAdapter for test verification only."""

    def __init__(self, handler, *, sessions=None, supported=True):
        self.client = httpx.Client(transport=httpx.MockTransport(handler))
        self.sessions = sessions
        self.supported = supported
        self.calls = []
        self.observed_pre_submit_status = []

    def supports(self, job) -> bool:
        return self.supported

    def submit(self, job, resume, profile, screening_answers) -> dict:
        self.calls.append((job.id, resume.id, profile.version, screening_answers))
        if self.sessions is not None:
            with self.sessions() as db:
                row = db.scalar(select(Application).where(Application.job_id == job.id))
                self.observed_pre_submit_status.append(row.status if row else None)
        response = self.client.post(
            "https://mock-employer.invalid/apply",
            json={"job_id": job.id, "resume_id": resume.id, "answers": screening_answers},
        )
        response.raise_for_status()
        return response.json()


def test_applications_disabled_by_default_without_adapter(env, monkeypatch):
    client, sessions, password = env
    login(client, password)
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(worker, "utcnow", lambda: now)
    uid, _, _, _ = _seed_automatic_workspace(sessions, now)

    # Default advance creates a review packet but never submits.
    worker.advance(uid)
    with sessions() as db:
        packet = db.scalar(select(Application).where(Application.user_id == uid))
        assert packet.status == "pending_approval"
        assert packet.applied_at is None
        run = db.scalar(select(AutomationRun).where(AutomationRun.user_id == uid, AutomationRun.action == "applications"))
        assert run.status == "completed"
        assert run.result == "Prepared 1 review packet(s). Manual action required; no authorized submission adapter."
        note = db.scalar(select(Notification).where(Notification.user_id == uid, Notification.kind == "manual_action_required"))
        assert note is not None


def test_submission_adapter_two_phase_commit_and_applied(env, monkeypatch):
    client, sessions, password = env
    login(client, password)
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(worker, "utcnow", lambda: now)
    uid, job_id, profile_id, resume_id = _seed_automatic_workspace(sessions, now)

    adapter = MockTransportAdapter(
        lambda _req: httpx.Response(200, json={"status": "applied", "verified": True, "evidence": "MOCK-RECEIPT-881"}),
        sessions=sessions,
    )
    worker.advance(uid, submission_adapter=adapter)

    assert len(adapter.calls) == 1
    assert adapter.calls[0][0] == job_id
    assert adapter.calls[0][1] == resume_id
    assert adapter.calls[0][2] == 1
    assert len(adapter.calls[0][3]) == 2
    assert adapter.observed_pre_submit_status == ["submitting"]

    with sessions() as db:
        app_row = db.scalar(select(Application).where(Application.job_id == job_id))
        assert app_row.status == "applied"
        assert app_row.evidence == "MOCK-RECEIPT-881"
        assert app_row.applied_at is not None
        assert len(app_row.snapshot["screening_answers"]) == 2
        events = [e.status for e in db.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id == app_row.id).order_by(ApplicationEvent.id))]
        assert events[-2:] == ["submitting", "applied"]
        run = db.scalar(select(AutomationRun).where(AutomationRun.user_id == uid, AutomationRun.action == "applications"))
        assert run.status == "completed"
        assert run.result == "Processed 1 records."
        assert db.scalar(select(Notification).where(Notification.user_id == uid, Notification.kind == "applied")) is not None


@pytest.mark.parametrize(
    "case",
    [
        "rule_not_running",
        "mode_not_automatic",
        "outside_working_hours",
        "adapter_unsupported",
        "job_filtered_out",
        "low_match_score",
        "not_eligible",
        "resume_unapproved",
        "resume_invalid_claims",
        "missing_screening_answer",
        "unapproved_screening_answer",
        "empty_screening_answer",
    ],
)
def test_submission_adapter_seven_gates_block_submission(env, monkeypatch, case):
    client, sessions, password = env
    login(client, password)
    # 2026-12-07 10:00 UTC == 15:30 Asia/Kolkata
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(worker, "utcnow", lambda: now)

    kwargs = {}
    supported = True
    if case == "mode_not_automatic":
        kwargs["rule_overrides"] = {"mode": "approval"}
    elif case == "outside_working_hours":
        kwargs["rule_overrides"] = {"start_hour": 18, "end_hour": 22}
    elif case == "adapter_unsupported":
        supported = False
    elif case == "job_filtered_out":
        kwargs["rule_overrides"] = {"company_blacklist": ["Acme"]}
    elif case == "low_match_score":
        kwargs["match_score"] = 70
    elif case == "not_eligible":
        kwargs["match_eligible"] = False
    elif case == "resume_unapproved":
        kwargs["resume_approved"] = False
    elif case == "resume_invalid_claims":
        kwargs["resume_text"] = "Experience\nInvented Principal Architect"
    elif case == "missing_screening_answer":
        kwargs["profile_overrides"] = {"screening_answers": [{"question": "Authorized to work in India?", "answer": "Yes", "approved": True}]}
    elif case == "unapproved_screening_answer":
        kwargs["profile_overrides"] = {
            "screening_answers": [
                {"question": "Authorized to work in India?", "answer": "Yes", "approved": True},
                {"question": "Years of Python experience?", "answer": "5 years", "approved": False},
            ]
        }
    elif case == "empty_screening_answer":
        kwargs["profile_overrides"] = {
            "screening_answers": [
                {"question": "Authorized to work in India?", "answer": "Yes", "approved": True},
                {"question": "Years of Python experience?", "answer": "   ", "approved": True},
            ]
        }

    uid, _, _, _ = _seed_automatic_workspace(sessions, now, **kwargs)
    if case == "rule_not_running":
        with sessions.begin() as db:
            db.scalar(select(AutomationRule).where(AutomationRule.user_id == uid)).state = "stopped"

    adapter = MockTransportAdapter(
        lambda _req: httpx.Response(200, json={"status": "applied", "verified": True, "evidence": "SHOULD-NOT-FIRE"}),
        supported=supported,
    )
    worker.advance(uid, submission_adapter=adapter)
    assert adapter.calls == []
    with sessions() as db:
        assert db.scalar(select(Application).where(Application.user_id == uid)) is None


def test_submission_adapter_duplicate_guard_and_timezone_daily_limit(env, monkeypatch):
    client, sessions, password = env
    login(client, password)
    # 2026-12-07 19:00 UTC == 2026-12-08 00:30 Asia/Kolkata (day start in UTC is 2026-12-07 18:30 UTC)
    now = datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(worker, "utcnow", lambda: now)

    uid, job1_id, pv_id, r1_id = _seed_automatic_workspace(
        sessions,
        now,
        job_overrides={"url": None, "title": "Python Engineer One"},
        rule_overrides={"daily_limit": 1},
    )
    with sessions.begin() as db:
        # Yesterday's IST application (18:00 UTC == 23:30 IST on Dec 7) must NOT count against Dec 8 IST limit.
        old_job = import_job(
            db,
            uid,
            JobInput(**{**ELIGIBLE_JOB, "title": "Python Engineer Zero", "url": None}),
            source="Greenhouse",
        )
        old_resume = Resume(
            user_id=uid,
            job_id=old_job.id,
            profile_version_id=pv_id,
            template="backend",
            data={"text": "Skills\nPython"},
            approved=True,
        )
        db.add(old_resume)
        db.flush()
        db.add(Application(
            user_id=uid,
            job_id=old_job.id,
            resume_id=old_resume.id,
            status="applied",
            evidence="OLD-REC",
            snapshot={},
            applied_at=datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc),
        ))

        # Second eligible job today (also with url=None to verify non-null url guard does not collide on None)
        job2 = import_job(
            db,
            uid,
            JobInput(**{**ELIGIBLE_JOB, "title": "Python Engineer Two", "url": None}),
            source="Greenhouse",
        )
        db.add(JobMatch(
            user_id=uid,
            job_id=job2.id,
            profile_version_id=pv_id,
            score=95,
            data={"score": 95, "evidence_coverage": 100, "eligibility": {"status": "pass", "automatic_submission_eligible": True}},
        ))
        db.add(Resume(
            user_id=uid,
            job_id=job2.id,
            profile_version_id=pv_id,
            template="backend",
            data={"text": "Skills\nPython\n\nProjects\nQueueEngine · Built a Python worker queue."},
            approved=True,
        ))

        # Foreign user application on matching fingerprint must NOT block Owner's duplicate guard.
        other = User(name="Tenant2", password_hash="unused")
        db.add(other)
        db.flush()
        other_pv = ProfileVersion(user_id=other.id, version=1, data=PROFILE)
        db.add(other_pv)
        db.flush()
        other_job = import_job(
            db,
            other.id,
            JobInput(**{**ELIGIBLE_JOB, "title": "Python Engineer One", "url": None}),
            source="Greenhouse",
        )
        other_resume = Resume(
            user_id=other.id,
            job_id=other_job.id,
            profile_version_id=other_pv.id,
            template="backend",
            data={"text": "Skills\nPython"},
            approved=True,
        )
        db.add(other_resume)
        db.flush()
        db.add(Application(
            user_id=other.id,
            job_id=other_job.id,
            resume_id=other_resume.id,
            status="applied",
            evidence="OTHER-TENANT-REC",
            snapshot={},
            applied_at=now,
        ))

    adapter = MockTransportAdapter(
        lambda _req: httpx.Response(200, json={"status": "applied", "verified": True, "evidence": "TODAY-REC-1"})
    )
    worker.advance(uid, submission_adapter=adapter)
    # Daily limit == 1 allows exactly one submission today (job1) and blocks job2.
    assert len(adapter.calls) == 1
    assert adapter.calls[0][0] == job1_id

    # Re-running with increased daily_limit submits job2, and duplicate guard skips already-applied job1.
    with sessions.begin() as db:
        rule = db.scalar(select(AutomationRule).where(AutomationRule.user_id == uid))
        rule.rules = {**rule.rules, "daily_limit": 5}
        db.add(AutomationRun(user_id=uid, action="applications", status="queued"))
    worker.advance(uid, submission_adapter=adapter)
    assert len(adapter.calls) == 2
    assert adapter.calls[1][0] != job1_id


@pytest.mark.parametrize(
    "mode,expected_status",
    [
        ("timeout", "submission_unverified"),
        ("oserror", "submission_unverified"),
        ("http_504", "submission_unverified"),
        ("empty_evidence", "submission_unverified"),
        ("unverified_flag", "submission_unverified"),
        ("missing_verification", "submission_unverified"),
        ("http_422", "failed"),
        ("status_failed", "failed"),
    ],
)
def test_submission_adapter_uncertain_and_failed_outcomes_never_retried(env, monkeypatch, mode, expected_status):
    client, sessions, password = env
    login(client, password)
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(worker, "utcnow", lambda: now)
    uid, job_id, _, _ = _seed_automatic_workspace(sessions, now)

    def handler(request: httpx.Request) -> httpx.Response:
        if mode == "timeout":
            raise httpx.ReadTimeout("Timed out", request=request)
        if mode == "oserror":
            raise OSError("Socket reset")
        if mode == "http_504":
            return httpx.Response(504, text="Gateway Timeout")
        if mode == "empty_evidence":
            return httpx.Response(200, json={"status": "applied", "verified": True, "evidence": "   "})
        if mode == "missing_verification":
            return httpx.Response(200, json={"status": "applied", "evidence": "UNVERIFIED"})
        if mode == "unverified_flag":
            return httpx.Response(200, json={"status": "applied", "verified": False, "evidence": "PENDING-1"})
        if mode == "http_422":
            return httpx.Response(422, json={"error": "Rejected"})
        return httpx.Response(200, json={"status": "failed", "reason": "Closed"})

    adapter = MockTransportAdapter(handler, sessions=sessions)
    worker.advance(uid, submission_adapter=adapter)
    assert len(adapter.calls) == 1
    assert adapter.observed_pre_submit_status == ["submitting"]

    with sessions() as db:
        app_row = db.scalar(select(Application).where(Application.job_id == job_id))
        assert app_row.status == expected_status
        assert app_row.applied_at is None

    # Re-running advance with a healthy adapter must NEVER auto-retry uncertain or failed outcomes.
    healthy = MockTransportAdapter(
        lambda _req: httpx.Response(200, json={"status": "applied", "verified": True, "evidence": "RETRY-SHOULD-NOT-RUN"})
    )
    with sessions.begin() as db:
        db.add(AutomationRun(user_id=uid, action="applications", status="queued"))
    worker.advance(uid, submission_adapter=healthy)
    assert healthy.calls == []
