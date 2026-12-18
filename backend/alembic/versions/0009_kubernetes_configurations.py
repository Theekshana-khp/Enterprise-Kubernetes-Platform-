"""Persist Kubernetes configuration drafts."""

from alembic import op
import sqlalchemy as sa

revision = "0009_kubernetes_configurations"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kubernetes_configurations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_connection_id", sa.Integer(), sa.ForeignKey("connected_repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_name", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(30), nullable=False, server_default="ORBIT_DRAFT"),
        sa.Column("validation_status", sa.String(20), nullable=False, server_default="NOT_VALIDATED"),
        sa.Column("validation_result", sa.JSON(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_kubernetes_configurations_user_id", "kubernetes_configurations", ["user_id"])
    op.create_index("ix_kubernetes_configurations_repository_connection_id", "kubernetes_configurations", ["repository_connection_id"])


def downgrade() -> None:
    op.drop_index("ix_kubernetes_configurations_repository_connection_id", table_name="kubernetes_configurations")
    op.drop_index("ix_kubernetes_configurations_user_id", table_name="kubernetes_configurations")
    op.drop_table("kubernetes_configurations")
