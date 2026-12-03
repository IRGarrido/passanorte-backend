"""Persist the login source so future analytics reconciliation does not rely on logs."""
from alembic import op
from services.auth.app.models.access import TouristAccess

revision = "20261129_auth_s6_logins"
down_revision = "20261129_auth_s6"
branch_labels = None
depends_on = None


def upgrade():
    TouristAccess.__table__.create(op.get_bind())


def downgrade():
    raise RuntimeError("Restore a coordinated backup to preserve access history.")
