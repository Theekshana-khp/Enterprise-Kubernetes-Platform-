"""Persistent Dockerfile management and version history.

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLE = "dockerfile_configurations"
INDEXES = (
    ("ix_dockerfile_configurations_repository_connection_id", ["repository_connection_id"]),
    ("ix_dockerfile_configurations_repository_analysis_id", ["repository_analysis_id"]),
    ("ix_dockerfile_configurations_repository_service_id", ["repository_service_id"]),
    ("ix_dockerfile_configurations_created_by", ["created_by"]),
    ("ix_dockerfile_repository_branch_path", ["repository_connection_id", "branch_name", "dockerfile_path"]),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("repository_connection_id", sa.Integer(), sa.ForeignKey("connected_repositories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("repository_analysis_id", sa.Integer(), sa.ForeignKey("repository_analysis.id", ondelete="SET NULL"), nullable=True),
            sa.Column("repository_service_id", sa.Integer(), sa.ForeignKey("repository_services.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dockerfile_path", sa.String(length=1024), nullable=False),
            sa.Column("dockerfile_name", sa.String(length=255), nullable=False),
            sa.Column("build_context_path", sa.String(length=1024), nullable=False, server_default="."),
            sa.Column("service_name", sa.String(length=255), nullable=False),
            sa.Column("branch_name", sa.String(length=255), nullable=False),
            sa.Column("source_type", sa.String(length=20), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="DETECTED"),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("dockerfile_content", sa.Text(), nullable=False),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("repository_blob_sha", sa.String(length=64), nullable=True),
            sa.Column("repository_commit_sha", sa.String(length=64), nullable=True),
            sa.Column("is_orbit_managed", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_selected", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("validation_status", sa.String(length=20), nullable=False, server_default="NOT_VALIDATED"),
            sa.Column("validation_result", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("validation_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("repository_connection_id", "branch_name", "dockerfile_path", "version", name="uq_dockerfile_repository_branch_path_version"),
        )
        inspector = sa.inspect(bind)
    else:
        # Recover databases where a prior startup created this table but failed
        # before Alembic advanced its version row. Never drop existing data.
        existing = {column["name"] for column in inspector.get_columns(TABLE)}
        required = {"id", "created_by", "dockerfile_path", "dockerfile_name", "branch_name", "source_type", "status", "version", "dockerfile_content", "is_selected", "validation_status", "validation_result", "created_at", "updated_at"}
        missing_required = sorted(required - existing)
        if missing_required:
            raise RuntimeError(f"Existing {TABLE} is incomplete; missing required columns: {', '.join(missing_required)}")
        if "repository_connection_id" not in existing:
            op.add_column(TABLE, sa.Column("repository_connection_id", sa.Integer(), nullable=True))
            existing.add("repository_connection_id")
            # Legacy versions used repository_id. It may contain either the
            # ORBIT connection row ID or GitHub's repository ID; scope matches
            # to the owner to avoid cross-user ambiguity.
            if "connected_repository_id" in existing:
                op.execute(sa.text("UPDATE dockerfile_configurations AS d SET repository_connection_id = (SELECT r.id FROM connected_repositories AS r WHERE r.id = d.connected_repository_id AND r.user_id = d.created_by) WHERE d.repository_connection_id IS NULL"))
            elif "repository_id" in existing:
                op.execute(sa.text("UPDATE dockerfile_configurations AS d SET repository_connection_id = (SELECT r.id FROM connected_repositories AS r WHERE r.id = d.repository_id AND r.user_id = d.created_by) WHERE d.repository_connection_id IS NULL"))
                op.execute(sa.text("UPDATE dockerfile_configurations AS d SET repository_connection_id = (SELECT r.id FROM connected_repositories AS r WHERE r.repository_id = d.repository_id AND r.user_id = d.created_by) WHERE d.repository_connection_id IS NULL"))
            unmatched = bind.execute(sa.text("SELECT count(*) FROM dockerfile_configurations WHERE repository_connection_id IS NULL")).scalar_one()
            if unmatched:
                raise RuntimeError(f"Cannot safely associate {unmatched} existing Dockerfile configuration(s) with an owned connected repository; no data was deleted")
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table(TABLE) as batch:
                    batch.alter_column("repository_connection_id", existing_type=sa.Integer(), nullable=False)
                    batch.create_foreign_key("fk_dockerfile_repository_connection", "connected_repositories", ["repository_connection_id"], ["id"], ondelete="CASCADE")
            else:
                op.alter_column(TABLE, "repository_connection_id", existing_type=sa.Integer(), nullable=False)
                op.create_foreign_key("fk_dockerfile_repository_connection", TABLE, "connected_repositories", ["repository_connection_id"], ["id"], ondelete="CASCADE")
        if "repository_analysis_id" not in existing:
            op.add_column(TABLE, sa.Column("repository_analysis_id", sa.Integer(), nullable=True))
            existing.add("repository_analysis_id")
        if "repository_service_id" not in existing:
            op.add_column(TABLE, sa.Column("repository_service_id", sa.Integer(), nullable=True))
            existing.add("repository_service_id")
        if "build_context_path" not in existing:
            op.add_column(TABLE, sa.Column("build_context_path", sa.String(length=1024), nullable=False, server_default="."))
        if "service_name" not in existing:
            op.add_column(TABLE, sa.Column("service_name", sa.String(length=255), nullable=True))
            if "repository_service_id" in existing:
                op.execute(sa.text("UPDATE dockerfile_configurations AS d SET service_name = COALESCE((SELECT s.service_name FROM repository_services AS s WHERE s.id = d.repository_service_id), (SELECT r.name FROM connected_repositories AS r WHERE r.id = d.repository_connection_id), 'application') WHERE d.service_name IS NULL"))
            else:
                op.execute(sa.text("UPDATE dockerfile_configurations AS d SET service_name = COALESCE((SELECT r.name FROM connected_repositories AS r WHERE r.id = d.repository_connection_id), 'application') WHERE d.service_name IS NULL"))
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table(TABLE) as batch:
                    batch.alter_column("service_name", existing_type=sa.String(length=255), nullable=False)
            else:
                op.alter_column(TABLE, "service_name", existing_type=sa.String(length=255), nullable=False)
        if "validation_at" not in existing:
            op.add_column(TABLE, sa.Column("validation_at", sa.DateTime(timezone=True), nullable=True))
        recoverable = (
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("repository_blob_sha", sa.String(length=64), nullable=True),
            sa.Column("repository_commit_sha", sa.String(length=64), nullable=True),
            sa.Column("is_orbit_managed", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        for column in recoverable:
            if column.name not in existing:
                op.add_column(TABLE, column)
        inspector = sa.inspect(bind)

    existing_indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    for name, columns in INDEXES:
        if name not in existing_indexes:
            op.create_index(name, TABLE, columns)

    unique_names = {constraint.get("name") for constraint in inspector.get_unique_constraints(TABLE)}
    if "uq_dockerfile_repository_branch_path_version" not in unique_names:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(TABLE) as batch:
                batch.create_unique_constraint("uq_dockerfile_repository_branch_path_version", ["repository_connection_id", "branch_name", "dockerfile_path", "version"])
        else:
            op.create_unique_constraint("uq_dockerfile_repository_branch_path_version", TABLE, ["repository_connection_id", "branch_name", "dockerfile_path", "version"])


def downgrade() -> None:
    op.drop_table(TABLE)
