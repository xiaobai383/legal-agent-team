"""Add authentication security state.

Revision ID: 0002_authentication_security
Revises: 0001_database_foundation
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision = "0002_authentication_security"
down_revision = "0001_database_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "refresh_tokens",
        sa.Column(
            "csrf_hash",
            sa.String(length=64),
            nullable=False,
            server_default="0" * 64,
        ),
    )
    op.alter_column("refresh_tokens", "csrf_hash", server_default=None)

    op.create_table(
        "login_rate_limits",
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_login_rate_limit_attempts"),
        sa.PrimaryKeyConstraint("key_hash", name="pk_login_rate_limits"),
    )
    op.create_index(
        "ix_login_rate_limits_blocked_until",
        "login_rate_limits",
        ["blocked_until"],
    )
    op.execute(sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE login_rate_limits TO legal_app"))


def downgrade() -> None:
    op.execute(
        sa.text(
            "REVOKE ALL PRIVILEGES ON TABLE login_rate_limits FROM legal_app"
        )
    )
    op.drop_index(
        "ix_login_rate_limits_blocked_until",
        table_name="login_rate_limits",
    )
    op.drop_table("login_rate_limits")
    op.drop_column("refresh_tokens", "csrf_hash")
