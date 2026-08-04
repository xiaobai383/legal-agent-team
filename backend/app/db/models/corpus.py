"""Versioned legal corpus records (milestone 4).

One row per article of a versioned law. The corpus is a shared knowledge base:
any authenticated tenant may read it, but only an admin under their own
identity may write records (see the RLS policy in migration 0004).
"""

from datetime import date
from uuid import UUID

from sqlalchemy import (
    Date,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.mixins import _UUIDTimestampModel


class LegalCorpusRecord(_UUIDTimestampModel):
    __tablename__ = "legal_corpus_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_legal_corpus_records_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_legal_corpus_records_tenant_id_users",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id",
            "title",
            "version",
            "article_no",
            name="uq_legal_corpus_records_article",
        ),
        Index(
            "ix_legal_corpus_records_title_version",
            "tenant_id",
            "title",
            "version",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    agency: Mapped[str | None] = mapped_column(String(200))
    region: Mapped[str | None] = mapped_column(String(100))
    effective_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    article_no: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
