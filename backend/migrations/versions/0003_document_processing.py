"""Add secure document processing tables.

Revision ID: 0003_document_processing
Revises: 0002_authentication_security
Create Date: 2026-07-28
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0003_document_processing"
down_revision = "0002_authentication_security"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UUID = postgresql.UUID(as_uuid=True)
UTC_TIMESTAMP = sa.DateTime(timezone=True)

_DOCUMENT_TABLES = (
    "documents",
    "document_pages",
    "document_placeholders",
    "document_redactions",
)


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


def _ownership_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
    ]


def _enable_rls() -> None:
    tenant_setting = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    user_setting = "NULLIF(current_setting('app.user_id', true), '')::uuid"
    predicate = f"tenant_id = {tenant_setting} AND user_id = {user_setting}"
    for table_name in _DOCUMENT_TABLES:
        op.execute(sa.text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY"))
        op.execute(
            sa.text(
                f"CREATE POLICY {table_name}_isolation ON {table_name} "
                f"USING ({predicate}) WITH CHECK ({predicate})"
            )
        )


def _grant_runtime_access() -> None:
    table_names = ", ".join(_DOCUMENT_TABLES)
    op.execute(
        sa.text(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table_names} TO legal_app"
        )
    )


def _revoke_runtime_access() -> None:
    table_names = ", ".join(_DOCUMENT_TABLES)
    op.execute(
        sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table_names} FROM legal_app")
    )


def upgrade() -> None:
    op.create_table(
        "documents",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("content_type", sa.String(length=200), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'uploaded'"),
            nullable=False,
        ),
        sa.Column(
            "page_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "redaction_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("wrapped_dek", sa.LargeBinary(), nullable=False),
        sa.Column("original_object_key", sa.String(length=500), nullable=False),
        sa.Column("failure_reason", sa.String(length=500), nullable=True),
        sa.Column("confirmed_at", UTC_TIMESTAMP, nullable=True),
        sa.CheckConstraint(
            "status IN ('uploaded', 'parsing', 'detecting', "
            "'awaiting_confirmation', 'confirmed', 'failed')",
            name="ck_documents_document_status",
        ),
        sa.CheckConstraint(
            "byte_size >= 0", name="ck_documents_document_byte_size_non_negative"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_documents_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_documents_tenant_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_documents"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "id", name="uq_documents_tenant_id"
        ),
    )
    op.create_index(
        "ix_documents_tenant_user_updated",
        "documents",
        ["tenant_id", "user_id", "updated_at"],
    )

    op.create_table(
        "document_pages",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("document_id", UUID, nullable=False),
        sa.Column("page_index", sa.Integer(), nullable=False),
        sa.Column("redacted_text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_document_pages_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "document_id"],
            ["documents.tenant_id", "documents.user_id", "documents.id"],
            name="fk_document_pages_tenant_id_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_pages"),
        sa.UniqueConstraint(
            "document_id", "page_index", name="uq_document_pages_document_id"
        ),
    )
    op.create_index(
        "ix_document_pages_tenant_user_document",
        "document_pages",
        ["tenant_id", "user_id", "document_id"],
    )

    op.create_table(
        "document_placeholders",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("document_id", UUID, nullable=False),
        sa.Column("token", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("encrypted_value", sa.LargeBinary(), nullable=False),
        sa.Column(
            "occurrence_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_document_placeholders_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "document_id"],
            ["documents.tenant_id", "documents.user_id", "documents.id"],
            name="fk_document_placeholders_tenant_id_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_placeholders"),
        sa.UniqueConstraint(
            "document_id", "token", name="uq_document_placeholders_document_id"
        ),
    )
    op.create_index(
        "ix_document_placeholders_tenant_user_document",
        "document_placeholders",
        ["tenant_id", "user_id", "document_id"],
    )

    op.create_table(
        "document_redactions",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("document_id", UUID, nullable=False),
        sa.Column("page_index", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("token", sa.String(length=120), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "end_offset > start_offset",
            name="ck_document_redactions_document_redaction_span_positive",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_document_redactions_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "document_id"],
            ["documents.tenant_id", "documents.user_id", "documents.id"],
            name="fk_document_redactions_tenant_id_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_redactions"),
    )
    op.create_index(
        "ix_document_redactions_tenant_user_document",
        "document_redactions",
        ["tenant_id", "user_id", "document_id"],
    )

    _enable_rls()
    _grant_runtime_access()


def downgrade() -> None:
    _revoke_runtime_access()
    op.drop_table("document_redactions")
    op.drop_table("document_placeholders")
    op.drop_table("document_pages")
    op.drop_table("documents")
