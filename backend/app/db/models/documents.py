"""Secure document processing models (milestone 3)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.mixins import _UUIDTimestampModel


class Document(_UUIDTimestampModel):
    """A tenant/user-owned source document moving through the secure pipeline.

    Only the wrapped per-document DEK and the storage key of the encrypted
    original bytes are persisted here — never plaintext content or a bare key.
    """

    __tablename__ = "documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_documents_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_documents_tenant_id_users",
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "user_id", "id", name="uq_documents_tenant_id"),
        CheckConstraint(
            "status IN ('uploaded', 'parsing', 'detecting', "
            "'awaiting_confirmation', 'confirmed', 'failed')",
            name="document_status",
        ),
        CheckConstraint("byte_size >= 0", name="document_byte_size_non_negative"),
        Index(
            "ix_documents_tenant_user_updated",
            "tenant_id",
            "user_id",
            "updated_at",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(200), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'uploaded'"),
    )
    page_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    redaction_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    original_object_key: Mapped[str] = mapped_column(String(500), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(String(500))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentPage(_UUIDTimestampModel):
    """One extracted page. Only redacted (placeholder) text is stored in the DB."""

    __tablename__ = "document_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_document_pages_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "document_id"],
            ["documents.tenant_id", "documents.user_id", "documents.id"],
            name="fk_document_pages_tenant_id_documents",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "document_id", "page_index", name="uq_document_pages_document_id"
        ),
        Index(
            "ix_document_pages_tenant_user_document",
            "tenant_id",
            "user_id",
            "document_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    redacted_text: Mapped[str] = mapped_column(Text, nullable=False)


class DocumentPlaceholder(_UUIDTimestampModel):
    """A stable value↔token mapping. The PII value is stored encrypted only."""

    __tablename__ = "document_placeholders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_document_placeholders_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "document_id"],
            ["documents.tenant_id", "documents.user_id", "documents.id"],
            name="fk_document_placeholders_tenant_id_documents",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "document_id", "token", name="uq_document_placeholders_document_id"
        ),
        Index(
            "ix_document_placeholders_tenant_user_document",
            "tenant_id",
            "user_id",
            "document_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    token: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    encrypted_value: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    occurrence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )


class DocumentRedaction(_UUIDTimestampModel):
    """One detected PII occurrence, positioned on a page and tied to a token.

    No plaintext PII value is stored here — the value lives encrypted on the
    owning :class:`DocumentPlaceholder`.
    """

    __tablename__ = "document_redactions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_document_redactions_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "document_id"],
            ["documents.tenant_id", "documents.user_id", "documents.id"],
            name="fk_document_redactions_tenant_id_documents",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "end_offset > start_offset", name="document_redaction_span_positive"
        ),
        Index(
            "ix_document_redactions_tenant_user_document",
            "tenant_id",
            "user_id",
            "document_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    token: Mapped[str] = mapped_column(String(120), nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
