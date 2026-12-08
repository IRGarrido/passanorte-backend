"""Recreate fresh prize inventory and redeem-code tables for the web panel.

The S5 revision archived the retired tourist-facing gifts in legacy_*
tables. The panel integration (SPE-05/06) reintroduces the prize
inventory as new, empty tables — the archive remains untouched.
"""
import sqlalchemy as sa
from alembic import op

from services.gamification.app.models.enrollment import RedeemCode
from services.gamification.app.models.route import Prize

revision = "20261203_gamification_panel"
down_revision = "20261128_gamification_s5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    Prize.__table__.create(op.get_bind())
    RedeemCode.__table__.create(op.get_bind())


def downgrade() -> None:
    RedeemCode.__table__.drop(op.get_bind())
    Prize.__table__.drop(op.get_bind())
