"""Retire gifts without deleting historical records or converting them into coupons."""
from alembic import op

revision = "20261128_gamification_s5"
down_revision = "20261123_gamification_s4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("prizes", "badges", "redeem_codes"):
        op.rename_table(name, "legacy_" + name, schema="gamification")


def downgrade() -> None:
    for name in ("prizes", "badges", "redeem_codes"):
        op.rename_table("legacy_" + name, name, schema="gamification")
