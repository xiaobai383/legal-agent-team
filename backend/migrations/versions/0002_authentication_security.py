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

    op.drop_constraint(
        "fk_audit_events_tenant_id_users",
        "audit_events",
        type_="foreignkey",
    )
    op.alter_column("audit_events", "user_id", nullable=True)
    op.create_foreign_key(
        "fk_audit_events_tenant_id_users",
        "audit_events",
        "users",
        ["tenant_id", "user_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.execute(sa.text("DROP POLICY audit_events_isolation ON audit_events"))
    tenant = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    user = "NULLIF(current_setting('app.user_id', true), '')::uuid"
    authenticated = f"tenant_id = {tenant} AND user_id = {user}"
    anonymous_login = (
        f"tenant_id = {tenant} AND user_id IS NULL AND {user} IS NULL "
        "AND event_type = 'auth.login_failed'"
    )
    op.execute(
        sa.text(
            "CREATE POLICY audit_events_authenticated ON audit_events "
            f"USING ({authenticated}) WITH CHECK ({authenticated})"
        )
    )
    op.execute(
        sa.text(
            "CREATE POLICY audit_events_login_failure ON audit_events "
            f"FOR INSERT WITH CHECK ({anonymous_login})"
        )
    )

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
    op.execute(sa.text("ALTER TABLE audit_events NO FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("DELETE FROM audit_events WHERE user_id IS NULL"))
    op.execute(sa.text("DROP POLICY audit_events_login_failure ON audit_events"))
    op.execute(sa.text("DROP POLICY audit_events_authenticated ON audit_events"))
    op.alter_column("audit_events", "user_id", nullable=False)
    tenant = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    user = "NULLIF(current_setting('app.user_id', true), '')::uuid"
    predicate = f"tenant_id = {tenant} AND user_id = {user}"
    op.execute(
        sa.text(
            "CREATE POLICY audit_events_isolation ON audit_events "
            f"USING ({predicate}) WITH CHECK ({predicate})"
        )
    )
    op.execute(sa.text("ALTER TABLE audit_events FORCE ROW LEVEL SECURITY"))
    op.drop_column("refresh_tokens", "csrf_hash")
