"""Add legal corpus records and admin flag.

Revision ID: 0004_legal_corpus_rag
Revises: 0003_document_processing
Create Date: 2026-08-03
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0004_legal_corpus_rag"
down_revision = "0003_document_processing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UUID = postgresql.UUID(as_uuid=True)
UTC_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_admin",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    op.create_table(
        "legal_corpus_records",
        sa.Column(
            "id",
            UUID,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("created_at", UTC_TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", UTC_TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("agency", sa.String(length=200), nullable=True),
        sa.Column("region", sa.String(length=100), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("article_no", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=500), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_legal_corpus_records_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_legal_corpus_records_tenant_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_legal_corpus_records"),
        sa.UniqueConstraint(
            "tenant_id",
            "title",
            "version",
            "article_no",
            name="uq_legal_corpus_records_article",
        ),
    )
    op.create_index(
        "ix_legal_corpus_records_title_version",
        "legal_corpus_records",
        ["tenant_id", "title", "version"],
    )

    # The corpus is a shared knowledge base: any authenticated tenant can read
    # it, but only the importing admin's own identity can write rows.
    op.execute(sa.text("ALTER TABLE legal_corpus_records ENABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("ALTER TABLE legal_corpus_records FORCE ROW LEVEL SECURITY"))
    op.execute(
        sa.text(
            "CREATE POLICY legal_corpus_records_read ON legal_corpus_records "
            "FOR SELECT USING (true)"
        )
    )
    op.execute(
        sa.text(
            "CREATE POLICY legal_corpus_records_write ON legal_corpus_records "
            "FOR ALL USING (tenant_id = "
            "NULLIF(current_setting('app.tenant_id', true), '')::uuid "
            "AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid) "
            "WITH CHECK (tenant_id = "
            "NULLIF(current_setting('app.tenant_id', true), '')::uuid "
            "AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)"
        )
    )
    op.execute(
        sa.text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "
            "legal_corpus_records TO legal_app"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "REVOKE ALL PRIVILEGES ON TABLE legal_corpus_records FROM legal_app"
        )
    )
    op.execute(
        sa.text("DROP POLICY legal_corpus_records_read ON legal_corpus_records")
    )
    op.execute(
        sa.text("DROP POLICY legal_corpus_records_write ON legal_corpus_records")
    )
    op.drop_table("legal_corpus_records")
    op.drop_column("users", "is_admin")
