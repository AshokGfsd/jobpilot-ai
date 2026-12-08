import os
from fastapi import APIRouter, Depends, HTTPException, Query
from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, JSON, String, Text, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from .auth import current_user
from .db import Base, get_db
from .model_client import IntelligenceUnavailable, cosine, embed_texts
from .models import ProfileEmbedding, ProfileVersion
from .evidence import profile_evidence
from .services import latest_profile, settings_for

router = APIRouter()


class JobEmbedding(Base):
    __tablename__ = "job_embeddings"
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(128))
    embedding: Mapped[list] = mapped_column(Vector(1024).with_variant(JSON, "sqlite"))


class MemoryIndex(Base):
    __tablename__ = "memory_indexes"
    version_id: Mapped[int] = mapped_column(ForeignKey("profile_versions.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(128))


def evidence_chunks(data):
    for row in profile_evidence(data):
        if row["section"] != "Contact":
            yield row["ref"], (row["ref"].split("/")[0] + ": " + row["text"])[:3500]


def chunks(data):
    return (text for _, text in evidence_chunks(data))


def rank_for_job(db, profile, job, settings, historical_job=None):
    """Return only IDs from the exact approved profile version; cache current job vectors."""
    if not settings.get("use_models", True):
        return []
    index = db.get(MemoryIndex, profile.id)
    if not index or index.model != model_name(settings):
        return []
    source = historical_job if historical_job is not None else {"title": job.title, "description": job.description}
    query = (str(source.get("title", "")) + " " + str(source.get("description", "")))[:4000]
    try:
        cached = db.get(JobEmbedding, job.id) if historical_job is None else None
        if cached is not None and cached.model == index.model:
            vector = cached.embedding
        else:
            vector = embed([query], settings)[0]
            if historical_job is None:
                db.merge(JobEmbedding(job_id=job.id, model=index.model, embedding=vector))
        allowed = {}
        for ref, chunk in evidence_chunks(profile.data):
            allowed.setdefault(chunk, []).append(ref)
        query_rows = select(ProfileEmbedding).where(ProfileEmbedding.user_id == profile.user_id,
                                                      ProfileEmbedding.version_id == profile.id)
        if db.bind.dialect.name == "postgresql":
            distance = ProfileEmbedding.embedding.cosine_distance(vector)
            rows = db.execute(query_rows.add_columns(distance).order_by(distance).limit(30)).all()
            ranked = [(row.text, 1 - score) for row, score in rows if score is not None]
        else:
            ranked = sorted(((row.text, cosine(row.embedding, vector)) for row in db.scalars(query_rows)),
                            key=lambda item: -item[1])[:30]
        return list(dict.fromkeys(ref for chunk, score in ranked if score > 0
                                  for ref in allowed.get(chunk, [])))[:20]
    except (HTTPException, IntelligenceUnavailable, ValueError, TypeError):
        return []


def embed(texts, settings):
    try:
        vectors = embed_texts(texts, settings)
    except IntelligenceUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if any(len(vector) != 1024 for vector in vectors):
        raise HTTPException(422, "Choose a 1024-dimensional embedding model, such as bge-m3")
    return vectors


def model_name(settings):
    return settings.get("ollama_embedding_model") or os.getenv("OLLAMA_EMBEDDING_MODEL", "bge-m3")


def ensure_memory_index(db, user_id, force=False):
    profile = latest_profile(db, user_id)
    if profile is None:
        raise HTTPException(409, "Approve a profile first")
    items = list(dict.fromkeys(chunks(profile.data)))
    settings = settings_for(db, user_id)
    db.execute(select(ProfileVersion.id).where(ProfileVersion.id == profile.id).with_for_update())
    current = db.get(MemoryIndex, profile.id)
    if not force and current and current.model == model_name(settings):
        return {"count": len(items), "profile_version": profile.version}
    vectors = []
    for i in range(0, len(items), 64):
        vectors.extend(embed(items[i:i + 64], settings))
    db.execute(select(ProfileVersion.id).where(ProfileVersion.id == profile.id).with_for_update())
    db.execute(delete(ProfileEmbedding).where(ProfileEmbedding.version_id == profile.id))
    db.merge(MemoryIndex(version_id=profile.id, model=model_name(settings)))
    db.add_all([ProfileEmbedding(user_id=user_id, version_id=profile.id, text=t, embedding=v)
                for t, v in zip(items, vectors, strict=True)])
    db.flush()
    return {"count": len(items), "profile_version": profile.version}


@router.post("/memory/index")
def index_memory(user=Depends(current_user), db=Depends(get_db)):
    result = ensure_memory_index(db, user.id, force=True)
    db.commit()
    return result


@router.get("/memory")
def search_memory(q: str = Query(default="", max_length=2000), user=Depends(current_user), db=Depends(get_db)):
    profile = latest_profile(db, user.id)
    settings = settings_for(db, user.id)
    index = db.get(MemoryIndex, profile.id) if profile else None
    if not index or index.model != model_name(settings):
        return {"profile_version": profile.version if profile else None, "items": [], "status": "index_required"}
    query = select(ProfileEmbedding).where(ProfileEmbedding.user_id == user.id,
                                            ProfileEmbedding.version_id == profile.id)
    if not q.strip():
        items = [{"text": row.text, "score": None} for row in db.scalars(query.limit(20))]
    else:
        vector = embed([q], settings)[0]
        if db.bind.dialect.name == "postgresql":
            distance = ProfileEmbedding.embedding.cosine_distance(vector)
            items = [{"text": row.text, "score": round(1 - d, 4)} for row, d in
                     db.execute(query.add_columns(distance).order_by(distance).limit(10))]
        else:
            items = sorted(({"text": row.text, "score": cosine(row.embedding, vector)}
                            for row in db.scalars(query)), key=lambda x: -x["score"])[:10]
    return {"profile_version": profile.version, "items": items, "status": "ready"}
