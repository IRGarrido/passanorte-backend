"""Timestamps required by the web-panel tourist spot view (createdAt/updatedAt)."""

import sqlalchemy as sa
from alembic import op

revision = "20261130_catalog_panel"
down_revision = "20261123_catalog_s4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tourist_spots", sa.Column("created_at", sa.DateTime), schema="catalog")
    op.add_column("tourist_spots", sa.Column("updated_at", sa.DateTime), schema="catalog")
    op.execute("UPDATE catalog.tourist_spots SET created_at = now(), updated_at = now()")


def downgrade() -> None:
    raise RuntimeError("Restore the pre-panel backup to reverse this migration.")
