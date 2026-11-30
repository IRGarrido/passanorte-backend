"""S6 economic facts and distinct tourist dimensions."""
from alembic import op
from services.insights.app.models.economy import CouponFact, EconomicFact, TouristDimension

revision = "20261129_insights_s6"
down_revision = "20261123_insights_s3"
branch_labels = None
depends_on = None


def upgrade():
    for model in (TouristDimension, EconomicFact, CouponFact):
        model.__table__.create(op.get_bind())


def downgrade():
    raise RuntimeError("Restore a coordinated backup to retain analytics and replay checkpoints.")
