"""API acceptance tests. All sessions, files and model results are local fixtures."""
import io
import secrets

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app import intelligence
from app.auth import _attempts
from app.db import Base, get_db
from app.main import app
from app.models import Job, User


@pytest.fixture
def environment(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'career.sqlite').as_posix()}")
    @event.listens_for(engine, "connect")
    def set_fk(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    def database():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = database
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
    assert client.patch("/api/settings", json={"use_models": False}).status_code == 200


def success(response):
    assert response.status_code == 200, response.text
    return response.json()


PROFILE = {"name": "Sample Engineer", "skills": ["Python", "PostgreSQL"],
           "projects": [{"name": "Catalog", "description": "Built a searchable catalog using Python."}]}
JOB = {"title": "Python Developer", "company": "Sample Co", "location": "Remote",
       "description": "Build Python and SQL tools.", "skills": ["Python", "SQL"],
       "url": "https://example.org/careers/1"}


def test_auth_csrf_origin_rate_and_revoke(environment):
    client, _, password = environment
    assert client.get("/api/jobs").status_code == 401
    assert client.post("/api/auth/login", headers={"Origin": "https://other.invalid"},
                       json={"password": password}).status_code == 403
    login(client, password)
    token = client.cookies["jobpilot_session"]
    assert client.put("/api/profile", json={"base_version": 0, "data": PROFILE},
                      headers={"X-CSRF-Token": "wrong"}).status_code == 403
    success(client.post("/api/auth/logout"))
    client.cookies.set("jobpilot_session", token)
    assert client.get("/api/auth/me").status_code == 401
    for _ in range(8):
        assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"password": password}).status_code == 429


def test_full_lifecycle_versioning_and_claims(environment, monkeypatch):
    client, sessions, password = environment
    login(client, password)
    assert success(client.get("/api/profile"))["version"] == 0
    assert success(client.put("/api/profile", json={"base_version": 0, "data": PROFILE}))["version"] == 1
    assert client.put("/api/profile", json={"base_version": 0, "data": PROFILE}).status_code == 409
    job = success(client.post("/api/jobs", json=JOB))
    assert success(client.post("/api/jobs", json=JOB))["id"] == job["id"]
    endpoint = f"/api/jobs/{job['id']}"
    match = success(client.post(endpoint + "/match"))
    assert 0 <= match["score"] <= 100
    resume = success(client.post(endpoint + "/resumes", json={"template": "backend", "pages": 1}))
    rid = resume["id"]
    assert resume["validation"]["valid"] and resume["profile_version"] == 1
    assert client.post(endpoint + "/applications", json={"resume_id": rid}).status_code == 409
    assert client.patch(f"/api/resumes/{rid}", json={"text": resume["text"] + "\nInvented employer"}).status_code == 422
    success(client.patch(f"/api/resumes/{rid}", json={"approved": True}))
    assert client.get(f"/api/resumes/{rid}/download?format=txt").text == resume["text"]
    assert client.get(f"/api/resumes/{rid}/download?format=docx").content.startswith(b"PK")
    record = success(client.post(endpoint + "/applications", json={"resume_id": rid}))
    assert record["status"] == "pending_approval"
    path = f"/api/applications/{record['id']}"
    assert success(client.post(endpoint + "/applications", json={"resume_id": rid}))["id"] == record["id"]
    assert client.patch(f"/api/resumes/{rid}", json={"approved": False}).status_code == 409
    assert client.patch(path, json={"status": "applied", "evidence": "receipt"}).status_code == 409
    assert success(client.post(path + "/approve"))["status"] == "manual_action_required"
    assert client.patch(path, json={"status": "applied"}).status_code == 422
    success(client.patch(path, json={"status": "applied", "evidence": "Owner recorded receipt 123"}))
    success(client.patch(path, json={"status": "interview_scheduled", "notes": "First round"}))
    assert success(client.get("/api/overview"))["conversion"] == 100
    new_profile = {**PROFILE, "skills": [*PROFILE["skills"], "Rust"]}
    success(client.put("/api/profile", json={"base_version": 1, "data": new_profile}))
    second = success(client.post(endpoint + "/resumes", json={}))
    assert second["profile_version"] == 2 and "Rust" in second["text"]
    assert "Rust" not in success(client.get(path))["resume"]["text"]
    assert success(client.get(endpoint))["match"] is None
    def fake_interview(profile, job, submitted, language, settings):
        assert "Rust" not in profile["skills"] and "Rust" not in submitted["text"]
        return {"questions": [{"category": "hr", "question": "Introduce yourself."},
                              {"category": "technical", "question": "Describe the catalog."}]}
    monkeypatch.setattr(intelligence, "prepare_interview", fake_interview)
    assert len(success(client.post(path + "/interview", json={"language": "en"}))["questions"]) == 2
    monkeypatch.setattr(intelligence, "evaluate_practice", lambda *args: {"score": 75, "feedback": "Add detail."})
    assert success(client.post(path + "/practice", json={"question_index": 1, "answer": "I built a catalog."}))["score"] == 75
    assert len(success(client.get(path))["attempts"]) == 1
    # A new session reads durable records independently of the request that created them.
    with sessions() as session:
        assert session.get(Job, job["id"]).title == JOB["title"]
    assert len(success(client.get("/api/profile/export"))["versions"]) == 2


def test_draft_upload_email_and_owner_boundary(environment):
    client, sessions, password = environment
    login(client, password)
    document = Document()
    document.add_paragraph("Example Candidate")
    document.add_paragraph("Builds Python applications")
    stream = io.BytesIO()
    document.save(stream)
    parsed = success(client.post("/api/profile/import", files={"file": ("resume.docx", stream.getvalue())}))
    assert "Example Candidate" in parsed["text"] and success(client.get("/api/profile"))["version"] == 0
    assert client.post("/api/profile/import", files={"file": ("broken.docx", b"invalid")}).status_code == 422
    email = {"raw_email": "Subject: Analyst\nFrom: alerts@example.org\n\nA remote role."}
    assert success(client.post("/api/jobs/email", json=email))["source"] == "email"
    assert client.post("/api/jobs", json={**JOB, "url": "javascript:void(0)"}).status_code == 422
    with sessions() as db:
        from app.schemas import JobInput
        from app.services import import_job
        foreign = User(name="Other", password_hash="unused")
        db.add(foreign)
        db.flush()
        private_id = import_job(db, foreign.id, JobInput(**JOB)).id
        db.commit()
    assert client.get(f"/api/jobs/{private_id}").status_code == 404
    assert client.post(f"/api/jobs/{private_id}/match").status_code == 404
    assert client.request("DELETE", "/api/profile", json={"confirm": "wrong"}).status_code == 422
    success(client.request("DELETE", "/api/profile", json={"confirm": "DELETE"}))
    assert client.get("/api/profile").status_code == 401
    login(client, password)
    assert success(client.get("/api/jobs")) == []
    with sessions() as db:
        assert db.get(Job, private_id) is not None


def test_edit_resume_preserves_coverage_and_rebuilds_evidence(environment):
    client, _, password = environment
    login(client, password)
    profile = {
        **PROFILE,
        "certifications": [{"name": "CKAD", "issuer": "CNCF", "date": "2025"}],
    }
    success(client.put("/api/profile", json={"base_version": 0, "data": profile}))
    job = success(client.post("/api/jobs", json=JOB))
    resume = success(client.post(f"/api/jobs/{job['id']}/resumes", json={"template": "backend", "pages": 1}))
    rid = resume["id"]
    initial_coverage = resume["keyword_coverage"]
    assert isinstance(initial_coverage, int) and initial_coverage == 50

    # Approving with unchanged text preserves keyword_coverage (BUG-005).
    approved_same = success(client.patch(f"/api/resumes/{rid}", json={"text": resume["text"], "approved": True}))
    assert approved_same["approved"] is True
    assert approved_same["keyword_coverage"] == initial_coverage

    # Toggling approval with omitted text also preserves keyword_coverage.
    unapproved = success(client.patch(f"/api/resumes/{rid}", json={"approved": False}))
    assert unapproved["approved"] is False
    assert unapproved["keyword_coverage"] == initial_coverage

    # Editing text clears keyword_coverage, resets approved unless set, and rebuilds evidence from (section, text) pairs (BUG-007).
    edited_text = "Skills\nPython\n\nCertifications\nCKAD · CNCF · 2025"
    edited = success(client.patch(f"/api/resumes/{rid}", json={"text": edited_text}))
    assert edited["approved"] is False
    assert edited["keyword_coverage"] is None
    assert [(e["section"], e["text"]) for e in edited["evidence"]] == [
        ("Skills", "Python"),
        ("Certifications", "CKAD · CNCF · 2025"),
    ]

    # Removing a section drops its evidence and changing text + approved=True keeps approval.
    narrowed = success(client.patch(f"/api/resumes/{rid}", json={"text": "Skills\nPython", "approved": True}))
    assert narrowed["approved"] is True
    assert narrowed["keyword_coverage"] is None
    assert [(e["section"], e["text"]) for e in narrowed["evidence"]] == [("Skills", "Python")]


def test_practice_without_interview_returns_validation_error(environment):
    # Guard the API against missing interview data; end-to-end lifecycle remains covered above.
    from app.application_api import practice
    from types import SimpleNamespace
    from app.schemas import PracticeInput
    from fastapi import HTTPException
    from unittest.mock import patch
    with patch("app.application_api.owned", return_value=SimpleNamespace(interview=None)):
        with pytest.raises(HTTPException) as error:
            practice(1, PracticeInput(question_index=0, answer="test"), SimpleNamespace(id=1), None)
        assert error.value.status_code == 422


def test_alert_parser_is_bounded_and_deduplicatable():
    from app.mail_ingest import parse_alert, MAX_BYTES
    raw = b"Subject: React developer\r\nMessage-ID: <example@example.org>\r\nContent-Type: text/plain\r\n\r\nReact and Node.js opening"
    a = parse_alert(raw)
    b = parse_alert(raw)
    assert a.details["alert_message_hash"] == b.details["alert_message_hash"]
    assert a.company == "Unspecified employer"
    assert a.details["alert_review_required"]
    assert parse_alert(b"x" * (MAX_BYTES + 1)) is None


def test_question_count_and_pack_guard():
    from app.schemas import InterviewInput, PracticeInput
    from pydantic import ValidationError
    from app.application_api import practice
    from types import SimpleNamespace
    from fastapi import HTTPException
    from unittest.mock import patch
    assert InterviewInput(question_count=10).question_count == 10
    with pytest.raises(ValidationError):
        InterviewInput(question_count=7)
    with patch("app.application_api.owned", return_value=SimpleNamespace(interview={"pack_id": "new", "questions": []})):
        with pytest.raises(HTTPException) as error:
            practice(1, PracticeInput(question_index=0, answer="test", pack_id="old"), SimpleNamespace(id=1), None)
        assert error.value.status_code == 409
