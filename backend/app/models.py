from datetime import datetime, timezone
import secrets

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


class Record:
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Owned(Record):
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(Record, Base):
    __tablename__ = "users"
    name: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    session_version: Mapped[int] = mapped_column(default=lambda: secrets.randbelow(2**30) + 1)


class Profile(Owned, Base):
    __tablename__ = "profiles"
    __table_args__ = (UniqueConstraint("user_id"),)
    version: Mapped[int] = mapped_column(default=0)


class ProfileVersion(Owned, Base):
    __tablename__ = "profile_versions"
    __table_args__ = (UniqueConstraint("user_id", "version"),)
    version: Mapped[int]
    data: Mapped[dict] = mapped_column(JSON)


class ProfileDocument(Owned, Base):
    __tablename__ = "profile_documents"
    filename: Mapped[str] = mapped_column(String(240))
    excerpt: Mapped[str] = mapped_column(Text)


class ProfileItem(Owned):
    version_id: Mapped[int] = mapped_column(ForeignKey("profile_versions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    data: Mapped[dict] = mapped_column(JSON)


class Skill(ProfileItem, Base):
    __tablename__ = "skills"


class Experience(ProfileItem, Base):
    __tablename__ = "experiences"


class Education(ProfileItem, Base):
    __tablename__ = "education"


class Project(ProfileItem, Base):
    __tablename__ = "projects"


class Certification(ProfileItem, Base):
    __tablename__ = "certifications"


class Preference(ProfileItem, Base):
    __tablename__ = "preferences"


class ProfileEmbedding(Owned, Base):
    __tablename__ = "profile_embeddings"
    version_id: Mapped[int] = mapped_column(ForeignKey("profile_versions.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list] = mapped_column(Vector(1024).with_variant(JSON(), "sqlite"))


class Company(Owned, Base):
    __tablename__ = "companies"
    __table_args__ = (UniqueConstraint("user_id", "name"),)
    name: Mapped[str] = mapped_column(String(300))


class Job(Owned, Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("user_id", "fingerprint"), UniqueConstraint("user_id", "url"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    company: Mapped[str] = mapped_column(String(300))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(2048))
    location: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(100), default="manual")
    skills: Mapped[list] = mapped_column(JSON, default=list)
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class JobMatch(Owned, Base):
    __tablename__ = "job_matches"
    __table_args__ = (UniqueConstraint("job_id", "profile_version_id"),)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    profile_version_id: Mapped[int] = mapped_column(ForeignKey("profile_versions.id", ondelete="CASCADE"))
    score: Mapped[float]
    data: Mapped[dict] = mapped_column(JSON)


class Resume(Owned, Base):
    __tablename__ = "generated_resumes"
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    profile_version_id: Mapped[int] = mapped_column(ForeignKey("profile_versions.id", ondelete="CASCADE"))
    template: Mapped[str] = mapped_column(String(100))
    data: Mapped[dict] = mapped_column(JSON)
    approved: Mapped[bool] = mapped_column(default=False)


class Application(Owned, Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("user_id", "job_id"),)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("generated_resumes.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(60), index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    snapshot: Mapped[dict] = mapped_column(JSON)
    interview: Mapped[dict] = mapped_column(JSON, default=dict)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApplicationEvent(Owned, Base):
    __tablename__ = "application_events"
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(60))
    message: Mapped[str] = mapped_column(Text)


class InterviewAnswer(Owned, Base):
    __tablename__ = "interview_answers"
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSON)


class InterviewSession(Owned, Base):
    __tablename__ = "interview_sessions"
    __table_args__ = (UniqueConstraint("application_id", "pack_id"),)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    pack_id: Mapped[str] = mapped_column(String(64))
    pack: Mapped[dict] = mapped_column(JSON)


class Setting(Owned, Base):
    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("user_id"),)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Notification(Owned, Base):
    __tablename__ = "notifications"
    kind: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(default=False)


class AuditLog(Owned, Base):
    __tablename__ = "audit_logs"
    action: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[int | None] = mapped_column(Integer)
