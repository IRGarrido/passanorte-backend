"""Order interest snapshots independently of broker delivery order."""
import sqlalchemy as sa
from alembic import op

revision = "20261129_auth_s6"
down_revision = "20261123_auth_s3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tourist_profiles", sa.Column("interests_version", sa.Integer(), nullable=False,
                                               server_default="0"), schema="auth")


def downgrade():
    op.drop_column("tourist_profiles", "interests_version", schema="auth")
