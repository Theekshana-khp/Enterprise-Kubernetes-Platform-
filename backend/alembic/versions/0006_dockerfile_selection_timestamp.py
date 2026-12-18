"""Track when a Dockerfile version was selected for build preparation.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("dockerfile_configurations"):
        columns = {column["name"] for column in inspector.get_columns("dockerfile_configurations")}
        if "selected_at" not in columns:
            op.add_column("dockerfile_configurations", sa.Column("selected_at", sa.DateTime(timezone=True), nullable=True))
        op.execute(sa.text("UPDATE dockerfile_configurations SET is_selected = false, selected_at = NULL WHERE is_selected = true AND repository_service_id IS NOT NULL AND id NOT IN (SELECT max(id) FROM dockerfile_configurations WHERE is_selected = true AND repository_service_id IS NOT NULL GROUP BY repository_connection_id, branch_name, repository_service_id)"))
        indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("dockerfile_configurations")}
        if "uq_dockerfile_selected_service" not in indexes:
            op.create_index("uq_dockerfile_selected_service", "dockerfile_configurations", ["repository_connection_id", "branch_name", "repository_service_id"], unique=True, postgresql_where=sa.text("is_selected = true AND repository_service_id IS NOT NULL"), sqlite_where=sa.text("is_selected = 1 AND repository_service_id IS NOT NULL"))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("dockerfile_configurations"):
        columns = {column["name"] for column in inspector.get_columns("dockerfile_configurations")}
        indexes = {index["name"] for index in inspector.get_indexes("dockerfile_configurations")}
        if "uq_dockerfile_selected_service" in indexes:
            op.drop_index("uq_dockerfile_selected_service", table_name="dockerfile_configurations")
        if "selected_at" in columns:
            op.drop_column("dockerfile_configurations", "selected_at")
