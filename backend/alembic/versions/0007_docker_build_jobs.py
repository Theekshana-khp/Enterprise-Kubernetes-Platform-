"""Persist Docker build status and live log output.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("docker_build_jobs"):
        op.create_table(
            "docker_build_jobs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("repository_connection_id", sa.Integer(), sa.ForeignKey("connected_repositories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dockerfile_configuration_id", sa.Integer(), sa.ForeignKey("dockerfile_configurations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("image_tag", sa.String(length=255), nullable=False),
            sa.Column("image_id", sa.String(length=128), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="QUEUED"),
            sa.Column("logs", sa.Text(), nullable=False, server_default=""),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_docker_build_jobs_user_id", "docker_build_jobs", ["user_id"])
        op.create_index("ix_docker_build_jobs_repository_connection_id", "docker_build_jobs", ["repository_connection_id"])
        op.create_index("ix_docker_build_jobs_dockerfile_configuration_id", "docker_build_jobs", ["dockerfile_configuration_id"])
        op.create_index("ix_docker_build_jobs_status", "docker_build_jobs", ["status"])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("docker_build_jobs"):
        op.drop_table("docker_build_jobs")
