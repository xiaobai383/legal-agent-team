"""Tenant-owned SQLAlchemy models."""

from datetime import datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import (
    Boolean,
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class _UUIDTimestampModel(Base):
    __abstract__: ClassVar[bool] = True

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Tenant(_UUIDTimestampModel):
    __tablename__ = "tenants"
    __table_args__ = (Index("ix_tenants_name", "name"),)

    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)


class User(_UUIDTimestampModel):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_users_tenant_id"),
        UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
        Index("ix_users_tenant_active", "tenant_id", "is_active"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("true"),
    )


class Session(_UUIDTimestampModel):
    __tablename__ = "sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "id", "summary_through_message_id"],
            ["messages.tenant_id", "messages.user_id", "messages.session_id", "messages.id"],
            name="fk_sessions_summary_through_message_id_messages",
            ondelete="SET NULL (summary_through_message_id)",
            use_alter=True,
        ),
        UniqueConstraint("tenant_id", "user_id", "id"),
        Index("ix_sessions_tenant_user_updated", "tenant_id", "user_id", "updated_at"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)
    summary_through_message_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
    )


class Message(_UUIDTimestampModel):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "session_id"],
            ["sessions.tenant_id", "sessions.user_id", "sessions.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "session_id",
            "id",
            name="uq_messages_tenant_user_session_id",
        ),
        UniqueConstraint("session_id", "sequence"),
        CheckConstraint(
            "role IN ('system', 'user', 'assistant', 'tool')",
            name="message_role",
        ),
        CheckConstraint(
            "length(redacted_content) > 0",
            name="redacted_content_not_empty",
        ),
        Index("ix_messages_tenant_user_session", "tenant_id", "user_id", "session_id"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    redacted_content: Mapped[str] = mapped_column(Text, nullable=False)


class RefreshToken(_UUIDTimestampModel):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("token_hash"),
        Index("ix_refresh_tokens_tenant_user", "tenant_id", "user_id"),
        Index("ix_refresh_tokens_family", "family_id"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    family_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(_UUIDTimestampModel):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
        ),
        Index("ix_audit_events_tenant_user_created", "tenant_id", "user_id", "created_at"),
        Index("ix_audit_events_event_type", "event_type"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    event_data: Mapped[dict[str, object]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )


class LoginRateLimit(Base):
    __tablename__ = "login_rate_limits"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="ck_login_rate_limit_attempts"),
        Index("ix_login_rate_limits_blocked_until", "blocked_until"),
    )

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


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
