"""Add secure local agent pairing, tasks, and cluster connections."""

from alembic import op
import sqlalchemy as sa

revision = "0010_local_agent"
down_revision = "0009_kubernetes_configurations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "local_agents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("approved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("agent_version", sa.String(50)),
        sa.Column("platform", sa.String(100)),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("token_expires_at", sa.DateTime(timezone=True)),
        sa.Column("previous_token_hash", sa.String(64)),
        sa.Column("previous_token_expires_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_local_agents_user_id", "local_agents", ["user_id"])
    op.create_index("ix_local_agents_token_hash", "local_agents", ["token_hash"], unique=True)
    op.create_index("ix_local_agents_status", "local_agents", ["status"])
    op.create_table(
        "agent_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Integer(), sa.ForeignKey("local_agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="CONNECTED"),
        sa.Column("connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("disconnected_at", sa.DateTime(timezone=True)),
    )
    for col in ("user_id", "agent_id", "status"):
        op.create_index(f"ix_agent_connections_{col}", "agent_connections", [col])
    op.create_table(
        "agent_pairings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_pairings_user_id", "agent_pairings", ["user_id"])
    op.create_index("ix_agent_pairings_code_hash", "agent_pairings", ["code_hash"], unique=True)
    op.create_table(
        "agent_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Integer(), sa.ForeignKey("local_agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="QUEUED"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    for col in ("user_id", "agent_id", "status"):
        op.create_index(f"ix_agent_tasks_{col}", "agent_tasks", [col])
    op.create_table(
        "agent_task_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("logs", sa.Text(), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_task_results_task_id", "agent_task_results", ["task_id"], unique=True)
    op.create_table(
        "kubernetes_cluster_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Integer(), sa.ForeignKey("local_agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("context_name", sa.String(255), nullable=False),
        sa.Column("cluster_name", sa.String(255), nullable=False),
        sa.Column("cluster_type", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="DETECTED"),
        sa.Column("selected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.Column("refreshed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_kubernetes_cluster_connections_user_id", "kubernetes_cluster_connections", ["user_id"])
    op.create_index("ix_kubernetes_cluster_connections_agent_id", "kubernetes_cluster_connections", ["agent_id"])


def downgrade() -> None:
    op.drop_table("kubernetes_cluster_connections")
    op.drop_table("agent_task_results")
    op.drop_table("agent_tasks")
    op.drop_table("agent_pairings")
    op.drop_table("agent_connections")
    op.drop_table("local_agents")
