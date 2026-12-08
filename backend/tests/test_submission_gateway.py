from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
import json
import httpx
import pytest

from app.submission_gateway import EmployerGateway, configured_adapter


def fixtures():
    scope = {"source": "Greenhouse", "board": "example", "company": "Example",
             "job_url": "https://boards.example.org/jobs/1", "external_job_id": "1",
             "permission_id": "test-permission", "expires_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}
    job = SimpleNamespace(id=1, source=scope["source"], company=scope["company"], url=scope["job_url"],
                          details={"provider_board": "example", "external_job_id": "1", "feed_status": "listed"})
    profile = SimpleNamespace(id=2, data={"name": "Fixture", "skills": ["React"]})
    resume = SimpleNamespace(id=3, job_id=1, profile_version_id=2, approved=True,
                             data={"text": "Contact\nFixture\n\nSkills\nReact"})
    return scope, job, profile, resume


def test_gateway_disabled_by_default(monkeypatch):
    monkeypatch.delenv("SUBMISSION_GATEWAY_ENABLED", raising=False)
    assert configured_adapter() is None


def test_gateway_exact_scope_receipt_and_no_unapproved_data():
    scope, job, profile, resume = fixtures()
    calls = []
    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        assert request.headers["Idempotency-Key"] == payload["idempotency_key"]
        assert request.url.host == "gateway.example.org"
        assert set(payload) == {"permission_id", "idempotency_key", "provider", "board", "external_job_id",
                                "job_url", "resume_text", "screening_answers"}
        return httpx.Response(201, json={"status": "accepted", "verified": True,
            "idempotency_key": payload["idempotency_key"], "external_job_id": "1",
            "permission_id": "test-permission", "receipt_id": "receipt-1"})
    adapter = EmployerGateway("https://gateway.example.org/applications", "x"*32, [scope],
                              transport=httpx.MockTransport(handler))
    assert adapter.supports(job)
    assert adapter.submit(job, resume, profile, []) == {"status": "applied", "verified": True, "evidence": "receipt-1"}
    assert adapter.idempotency_key(job, resume, profile) == calls[0]["idempotency_key"]
    job.details["external_job_id"] = "other"
    assert not adapter.supports(job)
    assert adapter.submit(job, resume, profile, [])["status"] == "failed"
    assert len(calls) == 1


def test_gateway_ambiguous_and_expired():
    scope, job, profile, resume = fixtures()
    adapter = EmployerGateway("https://gateway.example.org/applications", "x"*32, [scope],
                              transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"verified": True})))
    assert adapter.submit(job, resume, profile, [])["status"] == "submission_unverified"
    scope["expires_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    expired = EmployerGateway("https://gateway.example.org/applications", "x"*32, [scope])
    assert not expired.supports(job)
    with pytest.raises(ValueError):
        EmployerGateway("http://gateway.example.org/applications", "x"*32, [scope])
