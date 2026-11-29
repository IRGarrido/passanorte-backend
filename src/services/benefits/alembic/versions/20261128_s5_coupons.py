"""Coupons and immutable issue snapshots; no conversion of legacy gift codes."""
from alembic import op

from services.benefits.app.models.coupon import Coupon, Redemption

revision = "20261128_benefits_s5"
down_revision = "20261123_benefits_s4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    Coupon.__table__.create(op.get_bind())
    Redemption.__table__.create(op.get_bind())


def downgrade() -> None:
    raise RuntimeError("S5 contains economic records. Restore a coordinated backup instead of dropping redemptions.")
