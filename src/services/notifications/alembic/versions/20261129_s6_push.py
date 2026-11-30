"""Persist preferences, encrypted device tokens, delivery attempts and dead letters."""
import sqlalchemy as sa
from alembic import op
from services.notifications.app.models.push import Device, Preference, PushAudit, PushDelivery

revision = "20261129_notifications_s6"
down_revision = "20261123_notifications_s2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("notifications", sa.Column("source_categories", sa.JSON(), nullable=False,
                                             server_default="[]"), schema="notifications")
    for model in (Preference, Device, PushDelivery, PushAudit):
        model.__table__.create(op.get_bind())
    op.execute("INSERT INTO notifications.preferences SELECT DISTINCT user_id, true, true, -1 "
               "FROM notifications.notification_subscriptions ON CONFLICT DO NOTHING")


def downgrade():
    raise RuntimeError("Restore a coordinated backup to preserve delivery state.")
