"""Allow current Dockerfile versions to be saved into legacy schemas.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TABLE = "dockerfile_configurations"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLE):
        return

    columns = {column["name"]: column for column in inspector.get_columns(TABLE)}
    legacy_columns = {
        "repository_id": sa.Integer(),
        "improvement_explanation": sa.JSON(),
    }
    needs_relaxing = [
        name for name in legacy_columns
        if name in columns and not columns[name]["nullable"]
    ]
    if not needs_relaxing:
        return

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            for name in needs_relaxing:
                batch.alter_column(name, existing_type=legacy_columns[name], nullable=True)
        return

    for name in needs_relaxing:
        op.alter_column(TABLE, name, existing_type=legacy_columns[name], nullable=True)


def downgrade() -> None:
    # New rows created by the current schema legitimately leave these legacy
    # columns empty, so restoring NOT NULL would make those rows invalid.
    pass
