"""Explicit employer-authorized gateway contract. Disabled by default; never scrapes portals."""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from .resume import validate_resume

SUPPORTED = {"Greenhouse", "Lever", "Ashby"}


def https_url(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
        raise ValueError("Invalid authorized URL")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("An exact HTTPS URL is required")
    return value


class EmployerGateway:
    def __init__(self, endpoint, token, scopes, transport=None):
        self.endpoint = https_url(endpoint)
        if not isinstance(token, str) or len(token) < 24 or any(c.isspace() for c in token):
            raise ValueError("Configure an authorized gateway credential")
        if not isinstance(scopes, list) or not scopes or len(scopes) > 100:
            raise ValueError("Configure exact permitted employer postings")
        self.token, self.scopes, self.transport = token, {}, transport
        for scope in scopes:
            if not isinstance(scope, dict) or set(scope) != {"source", "board", "company", "job_url", "external_job_id", "permission_id", "expires_at"}:
                raise ValueError("Invalid employer scope")
            if scope["source"] not in SUPPORTED or not all(isinstance(v, str) and v.strip() for v in scope.values()):
                raise ValueError("Unsupported employer scope")
            https_url(scope["job_url"])
            expiry = datetime.fromisoformat(scope["expires_at"].replace("Z", "+00:00"))
            if expiry.tzinfo is None:
                raise ValueError("Permission expiry must include timezone")
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,150}", scope["permission_id"]):
                raise ValueError("Invalid permission reference")
            key = (scope["source"], scope["board"], scope["company"], scope["job_url"], scope["external_job_id"])
            if key in self.scopes:
                raise ValueError("Duplicate employer scope")
            self.scopes[key] = (scope["permission_id"], expiry)

    def scope(self, job):
        details = job.details or {}
        if details.get("feed_status") != "listed" or details.get("description_is_excerpt") or details.get("is_closed") or details.get("alert_review_required"):
            return None
        key = (job.source, details.get("provider_board"), job.company, job.url, str(details.get("external_job_id", "")))
        value = self.scopes.get(key)
        if not value or value[1] <= datetime.now(timezone.utc):
            return None
        return value[0]

    def supports(self, job):
        return self.scope(job) is not None

    def idempotency_key(self, job, resume, profile):
        # The same job/profile/resume revision has the same key even across process restarts.
        material = json.dumps([job.source, job.url, job.id, resume.id, profile.id,
                               job.details.get("job_revision", 0)], separators=(",", ":"))
        return "jobpilot-" + hashlib.sha256(material.encode()).hexdigest()

    def submit(self, job, resume, profile, screening_answers):
        permission = self.scope(job)
        if not permission or not resume.approved or resume.profile_version_id != profile.id or resume.job_id != job.id:
            return {"status": "failed", "reason": "Employer permission or approved resume is missing"}
        if resume.data.get("job_revision", 0) != job.details.get("job_revision", 0) or not validate_resume(profile.data, resume.data.get("text", ""))["valid"]:
            return {"status": "failed", "reason": "Approved resume or job revision changed"}
        key = self.idempotency_key(job, resume, profile)
        external_id = str(job.details["external_job_id"])
        body = {"permission_id": permission, "idempotency_key": key, "provider": job.source,
                "board": job.details["provider_board"], "external_job_id": external_id,
                "job_url": job.url, "resume_text": resume.data["text"],
                "screening_answers": [{"question": x["question"], "answer": x["answer"]} for x in screening_answers]}
        with httpx.Client(transport=self.transport, timeout=20, trust_env=False, follow_redirects=False) as client:
            with client.stream("POST", self.endpoint, headers={"Authorization": "Bearer " + self.token,
                               "Idempotency-Key": key, "Accept": "application/json"}, json=body) as response:
                # Any uncertain reply, including redirects, is not success and is not retried.
                if response.status_code not in (200, 201):
                    return {"status": "submission_unverified", "reason": "Gateway did not return a confirmed receipt"}
                buffer = bytearray()
                for chunk in response.iter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > 65536:
                        return {"status": "submission_unverified", "reason": "Gateway reply exceeded limit"}
                try:
                    receipt = json.loads(buffer)
                except (ValueError, TypeError):
                    return {"status": "submission_unverified"}
        if (not isinstance(receipt, dict) or receipt.get("status") != "accepted"
                or receipt.get("verified") is not True or receipt.get("idempotency_key") != key
                or receipt.get("external_job_id") != external_id or receipt.get("permission_id") != permission
                or not isinstance(receipt.get("receipt_id"), str)
                or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}", receipt["receipt_id"])):
            return {"status": "submission_unverified", "reason": "Gateway receipt did not match the request"}
        return {"status": "applied", "verified": True, "evidence": receipt["receipt_id"]}


def configured_adapter():
    if os.getenv("SUBMISSION_GATEWAY_ENABLED") != "1":
        return None
    return EmployerGateway(os.environ["SUBMISSION_GATEWAY_URL"], os.environ["SUBMISSION_GATEWAY_TOKEN"],
                           json.loads(os.environ["SUBMISSION_GATEWAY_SCOPES"]))
