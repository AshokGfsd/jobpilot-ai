from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app import memory, models, operations
from app.db import Base
from app.models import User, ProfileVersion, ProfileEmbedding, Company, Job
from app.memory import MemoryIndex, JobEmbedding


def test_semantic_rank_is_version_scoped_and_job_vector_cached(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "memory.db"))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine)
    vec = [1.0] + [0.0] * 1023
    calls = []
    def fake_embed(texts, settings):
        calls.extend(texts)
        return [vec for _ in texts]
    monkeypatch.setattr(memory, "embed", fake_embed)
    with sessions.begin() as db:
        user = User(name="Test", password_hash="fixture")
        db.add(user)
        db.flush()
        profile = ProfileVersion(user_id=user.id, version=1, data={"name": "Test", "skills": ["React"], "screening_answers": ["private"]})
        db.add(profile)
        company = Company(user_id=user.id, name="Test company")
        db.add(company)
        db.flush()
        job = Job(user_id=user.id, company_id=company.id, fingerprint="fixture", company="Test company",
                  title="React developer", description="React", details={}, skills=[])
        db.add(job)
        db.flush()
        db.add(MemoryIndex(version_id=profile.id, model="bge-m3"))
        db.add(ProfileEmbedding(user_id=user.id, version_id=profile.id, text="skills: React", embedding=vec))
        db.flush()
        settings = {"use_models": True, "ollama_embedding_model": "bge-m3"}
        assert memory.rank_for_job(db, profile, job, settings) == ["skills/0"]
        db.flush()
        assert db.get(JobEmbedding, job.id) is not None
        assert memory.rank_for_job(db, profile, job, settings) == ["skills/0"]
        assert len(calls) == 1
        assert list(memory.chunks(profile.data)) == ["skills: React"]
        assert memory.rank_for_job(db, profile, job, settings, historical_job={"title": "Historical", "description": "Old"}) == ["skills/0"]
        assert len(calls) == 2
    engine.dispose()
