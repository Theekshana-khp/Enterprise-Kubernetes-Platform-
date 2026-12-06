"""repository analysis, detected services, and synchronized branches

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "repository_analysis",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("repository_connection_id", sa.Integer(), sa.ForeignKey("connected_repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("detected_languages", sa.JSON(), nullable=False),
        sa.Column("detected_frameworks", sa.JSON(), nullable=False),
        sa.Column("build_tools", sa.JSON(), nullable=False),
        sa.Column("has_dockerfile", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_docker_compose", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_github_actions", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("project_structure", sa.JSON(), nullable=False),
        sa.Column("analysis_result", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("analyzed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_repository_analysis_repository_connection_id", "repository_analysis", ["repository_connection_id"])
    op.create_index("ix_repository_analysis_status", "repository_analysis", ["status"])

    op.create_table(
        "repository_services",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("analysis_id", sa.Integer(), sa.ForeignKey("repository_analysis.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service_name", sa.String(length=255), nullable=False),
        sa.Column("service_path", sa.String(length=1024), nullable=False),
        sa.Column("language", sa.String(length=100), nullable=True),
        sa.Column("framework", sa.String(length=100), nullable=True),
        sa.Column("build_tool", sa.String(length=100), nullable=True),
        sa.Column("dockerfile_path", sa.String(length=1024), nullable=True),
        sa.Column("entry_point", sa.String(length=1024), nullable=True),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column("detection_confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("detection_evidence", sa.JSON(), nullable=False),
    )
    op.create_index("ix_repository_services_analysis_id", "repository_services", ["analysis_id"])

    op.create_table(
        "repository_branches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("connected_repository_id", sa.Integer(), sa.ForeignKey("connected_repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_name", sa.String(length=255), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_commit_sha", sa.String(length=64), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_repository_branches_connected_repository_id", "repository_branches", ["connected_repository_id"])
    op.create_unique_constraint("uq_repository_branch_connection_name", "repository_branches", ["connected_repository_id", "branch_name"])


def downgrade() -> None:
    op.drop_table("repository_branches")
    op.drop_table("repository_services")
    op.drop_table("repository_analysis")
