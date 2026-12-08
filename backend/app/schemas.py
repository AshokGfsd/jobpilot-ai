from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ProfileInput(Input):
    data: dict[str, Any]
    base_version: int = Field(ge=0)

    @field_validator("data")
    @classmethod
    def check_profile(cls, value):
        if not value or not str(value.get("name", "")).strip():
            raise ValueError("Provide your name to approve a profile")
        for key in ("name", "email", "summary", "location"):
            if key in value and not isinstance(value[key], str):
                raise ValueError(f"{key} must be text")
        if len(str(value)) > 150_000:
            raise ValueError("Profile exceeds 150000 characters")
        for key in ("skills", "projects", "experience", "education"):
            items = value.get(key, [])
            if not isinstance(items, list) or len(items) > 500:
                raise ValueError(f"{key} must be a list of up to 500 entries")
            if key == "skills" and any(not isinstance(i, str) or not i.strip() for i in items):
                raise ValueError("Each skill must be nonempty text")
            if key in {"projects", "experience"} and any(not isinstance(i, dict) for i in items):
                raise ValueError(f"Each {key} entry must be an object")
        return value


class JobInput(Input):
    title: str = Field(min_length=1, max_length=300)
    company: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=150000)
    url: str | None = Field(default=None, max_length=2048)
    location: str = Field(default="", max_length=300)
    skills: list[str] = Field(default_factory=list, max_length=300)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("url", mode="before")
    @classmethod
    def web_url(cls, value):
        if not value:
            return None
        if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
            raise ValueError("Invalid job URL")
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Use an HTTPS application URL without credentials")
        return parsed._replace(fragment="").geturl()


class ReviewedJobInput(JobInput):
    expected_revision: int = Field(ge=0)
    verified_description: Literal[True]


class RewriteApproval(Input):
    ref: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=15000)
    text: str = Field(min_length=1, max_length=1200)
    confirm: Literal[True]


class ResumeInput(Input):
    template: str = Field(default="software-engineer", min_length=1, max_length=100)
    pages: Literal[1, 2] = 2


class ResumeUpdate(Input):
    text: str | None = Field(default=None, min_length=1, max_length=50000)
    approved: bool | None = None


class Prepare(Input):
    resume_id: int = Field(gt=0)


class ApplicationUpdate(Input):
    status: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=20000)
    evidence: str | None = Field(default=None, max_length=5000)
    recruiter: str | None = Field(default=None, max_length=500)


class InterviewInput(Input):
    language: Literal["en", "ta", "tanglish"] = "en"
    question_count: Literal[5, 10, 15] | None = None


class PracticeInput(InterviewInput):
    question_index: int = Field(ge=0)
    pack_id: str | None = Field(default=None, max_length=64)
    answer: str = Field(min_length=1, max_length=8000)


class RawEmail(Input):
    raw_email: str = Field(min_length=1, max_length=200000)


class Erase(Input):
    confirm: Literal["DELETE"]
