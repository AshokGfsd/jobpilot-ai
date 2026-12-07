"""Persist provider configuration, queue state and versioned semantic indexes."""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def owner():
    return sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


def upgrade():
    op.create_table("job_providers", sa.Column("id", sa.Integer(), primary_key=True), owner(),
        sa.Column("name", sa.String(100), nullable=False), sa.Column("board", sa.String(120), nullable=False),
        sa.Column("last_sync", sa.DateTime(timezone=True)), sa.Column("error", sa.String(200)),
        sa.UniqueConstraint("user_id","name"))
    op.create_index("ix_job_providers_user_id", "job_providers", ["user_id"])
    op.create_table("automation_rules", sa.Column("id", sa.Integer(), primary_key=True), owner(),
        sa.Column("state", sa.String(32), nullable=False), sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("next_run", sa.DateTime(timezone=True)), sa.UniqueConstraint("user_id"))
    op.create_table("automation_runs", sa.Column("id", sa.Integer(), primary_key=True), owner(),
        sa.Column("action", sa.String(40), nullable=False), sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False), sa.Column("result", sa.Text(), nullable=False))
    op.create_index("ix_automation_runs_user_id","automation_runs",["user_id"])
    op.create_index("ix_automation_runs_status","automation_runs",["status"])
    op.create_table("job_embeddings",
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("embedding", Vector(1024).with_variant(sa.JSON(), "sqlite"), nullable=False))
    op.create_table("memory_indexes", sa.Column("version_id", sa.Integer(),
        sa.ForeignKey("profile_versions.id", ondelete="CASCADE"), primary_key=True), sa.Column("model", sa.String(128), nullable=False))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE INDEX ix_profile_embeddings_cosine ON profile_embeddings USING hnsw (embedding vector_cosine_ops)")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.drop_index("ix_profile_embeddings_cosine", table_name="profile_embeddings")
    for table in ("memory_indexes", "job_embeddings", "automation_runs", "automation_rules", "job_providers"):
        op.drop_table(table)
