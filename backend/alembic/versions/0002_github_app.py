"""add GitHub App connections and repositories

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "github_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("github_user_id", sa.Integer(), nullable=False),
        sa.Column("github_username", sa.String(length=255), nullable=False),
        sa.Column("installation_id", sa.Integer(), nullable=False),
        sa.Column("encrypted_access_token", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="connected"),
        sa.Column("connected_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_github_connections_user_id", "github_connections", ["user_id"], unique=True)

    op.create_table(
        "github_oauth_states",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_github_oauth_states_user_id", "github_oauth_states", ["user_id"])
    op.create_index("ix_github_oauth_states_state_hash", "github_oauth_states", ["state_hash"], unique=True)

    op.create_table(
        "connected_repositories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("github_connection_id", sa.Integer(), sa.ForeignKey("github_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("owner", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=511), nullable=False),
        sa.Column("clone_url", sa.String(length=1024), nullable=False),
        sa.Column("html_url", sa.String(length=1024), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("language", sa.String(length=100), nullable=True),
        sa.Column("default_branch", sa.String(length=255), nullable=False),
        sa.Column("selected_branch", sa.String(length=255), nullable=False),
        sa.Column("private", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "repository_id", name="uq_connected_repo_user_repository"),
    )
    op.create_index("ix_connected_repositories_user_id", "connected_repositories", ["user_id"])
    op.create_index("ix_connected_repositories_github_connection_id", "connected_repositories", ["github_connection_id"])
    op.create_index("ix_connected_repositories_project_id", "connected_repositories", ["project_id"])


def downgrade() -> None:
    op.drop_table("connected_repositories")
    op.drop_table("github_oauth_states")
    op.drop_table("github_connections")
