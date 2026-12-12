"""Compatibility marker for databases already stamped at revision 0004.

Revision ID: 0004
Revises: 0003

The database volume used by earlier local deployments records revision ``0004``,
but that revision file is absent from this checkout. Keep the revision in the
history so those databases can start without resetting their data. New
databases run through this no-op after applying the checked-in schema at 0003.
"""

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
