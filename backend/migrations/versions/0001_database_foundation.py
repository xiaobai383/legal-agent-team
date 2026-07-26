"""Create the tenant-isolated database foundation.

Revision ID: 0001_database_foundation
Revises:
Create Date: 2026-07-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0001_database_foundation"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


UUID = postgresql.UUID(as_uuid=True)
UTC_TIMESTAMP = sa.DateTime(timezone=True)


def _identity_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "id",
            UUID,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("created_at", UTC_TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", UTC_TIMESTAMP, server_default=sa.func.now(), nullable=False),
    ]


def _enable_rls() -> None:
    tenant_setting = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    user_setting = "NULLIF(current_setting('app.user_id', true), '')::uuid"
    tenant_only = f"tenant_id = {tenant_setting}"
    tenant_and_user = f"tenant_id = {tenant_setting} AND user_id = {user_setting}"

    for table_name in (
        "tenants",
        "users",
        "sessions",
        "messages",
        "refresh_tokens",
        "audit_events",
    ):
        op.execute(sa.text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY"))

    policies = {
        "tenants": f"id = {tenant_setting}",
        "users": tenant_only,
        "sessions": tenant_and_user,
        "messages": tenant_and_user,
        "refresh_tokens": tenant_and_user,
        "audit_events": tenant_and_user,
    }
    for table_name, predicate in policies.items():
        op.execute(
            sa.text(
                f"CREATE POLICY {table_name}_isolation ON {table_name} "
                f"USING ({predicate}) WITH CHECK ({predicate})"
            )
        )


def _grant_runtime_access() -> None:
    table_names = ", ".join(
        (
            "tenants",
            "users",
            "sessions",
            "messages",
            "refresh_tokens",
        )
    )
    op.execute(sa.text("GRANT USAGE ON SCHEMA public TO legal_app"))
    op.execute(
        sa.text(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table_names} TO legal_app"
        )
    )
    op.execute(
        sa.text("GRANT SELECT, INSERT ON TABLE audit_events TO legal_app")
    )


def _revoke_runtime_access() -> None:
    table_names = ", ".join(
        (
            "tenants",
            "users",
            "sessions",
            "messages",
            "refresh_tokens",
            "audit_events",
        )
    )
    op.execute(
        sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table_names} FROM legal_app")
    )
    op.execute(sa.text("REVOKE USAGE ON SCHEMA public FROM legal_app"))


def upgrade() -> None:
    op.create_table(
        "tenants",
        *_identity_columns(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_tenants"),
        sa.UniqueConstraint("name", name="uq_tenants_name"),
    )
    op.create_index("ix_tenants_name", "tenants", ["name"])

    op.create_table(
        "users",
        *_identity_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_users_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("tenant_id", "email", name="uq_users_tenant_id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])
    op.create_index("ix_users_tenant_active", "users", ["tenant_id", "is_active"])

    op.create_table(
        "sessions",
        *_identity_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("title", sa.String(length=500), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("summary_through_message_id", UUID, nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_sessions_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_sessions_tenant_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sessions"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "id", name="uq_sessions_tenant_id"
        ),
    )
    op.create_index(
        "ix_sessions_tenant_user_updated",
        "sessions",
        ["tenant_id", "user_id", "updated_at"],
    )

    op.create_table(
        "messages",
        *_identity_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("session_id", UUID, nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("redacted_content", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "role IN ('system', 'user', 'assistant', 'tool')",
            name="ck_messages_message_role",
        ),
        sa.CheckConstraint(
            "length(redacted_content) > 0",
            name="ck_messages_redacted_content_not_empty",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_messages_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "session_id"],
            ["sessions.tenant_id", "sessions.user_id", "sessions.id"],
            name="fk_messages_tenant_id_sessions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_messages"),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "session_id",
            "id",
            name="uq_messages_tenant_user_session_id",
        ),
        sa.UniqueConstraint("session_id", "sequence", name="uq_messages_session_id"),
    )
    op.create_index(
        "ix_messages_tenant_user_session",
        "messages",
        ["tenant_id", "user_id", "session_id"],
    )
    op.create_foreign_key(
        "fk_sessions_summary_through_message_id_messages",
        "sessions",
        "messages",
        ["tenant_id", "user_id", "id", "summary_through_message_id"],
        ["tenant_id", "user_id", "session_id", "id"],
        ondelete="SET NULL (summary_through_message_id)",
    )

    op.create_table(
        "refresh_tokens",
        *_identity_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("family_id", UUID, nullable=False),
        sa.Column("expires_at", UTC_TIMESTAMP, nullable=False),
        sa.Column("revoked_at", UTC_TIMESTAMP, nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_refresh_tokens_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_refresh_tokens_tenant_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_refresh_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )
    op.create_index(
        "ix_refresh_tokens_tenant_user",
        "refresh_tokens",
        ["tenant_id", "user_id"],
    )
    op.create_index("ix_refresh_tokens_family", "refresh_tokens", ["family_id"])

    op.create_table(
        "audit_events",
        *_identity_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column(
            "event_data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_audit_events_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_audit_events_tenant_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
    )
    op.create_index(
        "ix_audit_events_tenant_user_created",
        "audit_events",
        ["tenant_id", "user_id", "created_at"],
    )
    op.create_index("ix_audit_events_event_type", "audit_events", ["event_type"])

    _enable_rls()
    _grant_runtime_access()


def downgrade() -> None:
    _revoke_runtime_access()
    op.drop_table("audit_events")
    op.drop_table("refresh_tokens")
    op.drop_constraint(
        "fk_sessions_summary_through_message_id_messages",
        "sessions",
        type_="foreignkey",
    )
    op.drop_table("messages")
    op.drop_table("sessions")
    op.drop_table("users")
    op.drop_table("tenants")
