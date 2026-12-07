"""PostgreSQL + pgvector Alembic migration and HNSW cosine similarity test."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.models import ProfileEmbedding, ProfileVersion, User
from app.memory import MemoryIndex


TEST_POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "")
pytestmark = pytest.mark.skipif(not TEST_POSTGRES_URL, reason="TEST_POSTGRES_URL not set")


def _alembic(backend_dir: Path, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": TEST_POSTGRES_URL}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *args],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"


def test_postgres_migrations_and_pgvector_hnsw_cosine():
    backend_dir = Path(__file__).resolve().parents[1]
    _alembic(backend_dir, "upgrade", "head")
    _alembic(backend_dir, "downgrade", "base")
    _alembic(backend_dir, "upgrade", "head")

    engine = create_engine(TEST_POSTGRES_URL)
    sessions = sessionmaker(engine, expire_on_commit=False)
    user_id = None
    try:
        with engine.connect() as conn:
            ext = conn.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'")).scalar_one()
            assert ext == "vector"
            idx = conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_profile_embeddings_cosine'")
            ).scalar_one()
            assert "USING hnsw" in idx
            assert "vector_cosine_ops" in idx

        v1 = [1.0] + [0.0] * 1023
        v2 = [0.0, 1.0] + [0.0] * 1022
        with sessions.begin() as db:
            user = User(name="pg-migration-test-user", password_hash="unused")
            db.add(user)
            db.flush()
            user_id = user.id
            pv = ProfileVersion(user_id=user.id, version=1, data={"name": "PG Tester", "skills": ["Python"]})
            db.add(pv)
            db.flush()
            db.add(MemoryIndex(version_id=pv.id, model="bge-m3"))
            db.add_all([
                ProfileEmbedding(user_id=user.id, version_id=pv.id, text="skills: Python", embedding=v1),
                ProfileEmbedding(user_id=user.id, version_id=pv.id, text="skills: Go", embedding=v2),
            ])

        with sessions() as db:
            distance = ProfileEmbedding.embedding.cosine_distance(v1)
            rows = db.execute(
                select(ProfileEmbedding, distance)
                .where(ProfileEmbedding.user_id == user_id)
                .order_by(distance)
                .limit(2)
            ).all()
            assert len(rows) == 2
            assert rows[0][0].text == "skills: Python"
            assert round(1 - rows[0][1], 4) == 1.0
            assert rows[1][0].text == "skills: Go"
            assert round(1 - rows[1][1], 4) == 0.0
    finally:
        if user_id is not None:
            with sessions.begin() as db:
                row = db.get(User, user_id)
                if row is not None:
                    db.delete(row)
        engine.dispose()
