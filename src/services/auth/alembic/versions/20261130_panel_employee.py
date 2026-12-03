"""Reintroduce the web-panel operator role ("employee") for the painel integration.

The S3 migration renamed the legacy S1 value 'employee' to 'supplier' and
deactivated those accounts; that historical guard is preserved (the accounts
stay inactive). This revision adds the enum value back as a NEW role for
panel operators created via the panel adapter, plus the login handle
("username") and audit timestamps the panel contract requires.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261130_auth_panel"
down_revision = "20261129_auth_s6_logins"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE auth.user_role ADD VALUE IF NOT EXISTS 'employee' BEFORE 'supplier'")
    op.add_column("users", sa.Column("username", sa.String(100)), schema="auth")
    op.create_index("uq_users_username", "users", ["username"], unique=True, schema="auth")
    op.add_column("users", sa.Column("created_at", sa.DateTime), schema="auth")
    op.add_column("users", sa.Column("updated_at", sa.DateTime), schema="auth")
    op.execute("UPDATE auth.users SET created_at = now(), updated_at = now()")


def downgrade() -> None:
    raise RuntimeError("Restore the pre-panel backup to reverse this migration.")
