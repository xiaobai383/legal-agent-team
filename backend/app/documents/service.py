"""Secure document lifecycle service: upload → parse/detect/redact → confirm.

Orchestrates the synchronous state machine over tenant/user-isolated storage.
Only the wrapped DEK, the storage key of the encrypted original, encrypted
placeholder values and redacted text are ever persisted — never plaintext PII
or bare key material. The owner can reconstruct the original on demand; it is
decrypted in memory and never written back in the clear.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.auth.service import UserIdentity
from app.config import Settings
from app.db.models import (
    AuditEvent,
    Document,
    DocumentPage,
    DocumentPlaceholder,
    DocumentRedaction,
)
from app.db.session import database_transaction
from app.documents.crypto import DocumentCipher, generate_dek
from app.documents.extraction import extract_pages
from app.documents.pipeline import process_pages
from app.documents.storage import build_object_key, get_object_store


class DocumentNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class DocumentSummary:
    id: UUID
    filename: str
    content_type: str
    byte_size: int
    status: str
    page_count: int
    redaction_count: int
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None


@dataclass(frozen=True)
class PageView:
    page_index: int
    redacted_text: str


@dataclass(frozen=True)
class PlaceholderView:
    token: str
    category: str
    occurrence_count: int


@dataclass(frozen=True)
class RedactionView:
    page_index: int
    category: str
    token: str
    start_offset: int
    end_offset: int


@dataclass(frozen=True)
class DocumentDetail:
    summary: DocumentSummary
    pages: list[PageView]
    placeholders: list[PlaceholderView]
    redactions: list[RedactionView]


@dataclass(frozen=True)
class OriginalPage:
    page_index: int
    text: str


class DocumentService:
    def __init__(
        self,
        session_factory: sessionmaker[OrmSession],
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self._cipher = DocumentCipher(settings.document_master_kek.get_secret_value())
        self._store = get_object_store(settings)

    def upload(
        self,
        identity: UserIdentity,
        *,
        filename: str,
        content_type: str | None,
        data: bytes,
    ) -> DocumentSummary:
        resolved_type = (content_type or "").split(";", 1)[0].strip()
        if resolved_type not in self.settings.document_allowed_mime_types:
            raise ValueError(f"Unsupported content type: {resolved_type or 'unknown'}")
        if not data:
            raise ValueError("Uploaded file is empty")
        if len(data) > self.settings.document_max_bytes:
            raise ValueError("Uploaded file exceeds the maximum allowed size")

        dek = generate_dek()
        wrapped_dek = self._cipher.wrap_dek(dek)
        encrypted_original = self._cipher.encrypt(data, dek)

        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            document = Document(
                tenant_id=identity.tenant_id,
                user_id=identity.id,
                filename=filename,
                content_type=resolved_type,
                byte_size=len(data),
                status="uploaded",
                wrapped_dek=wrapped_dek,
                original_object_key="",
            )
            database.add(document)
            database.flush()
            object_key = build_object_key(identity.tenant_id, document.id, "original")
            document.original_object_key = object_key
            self._store.put(object_key, encrypted_original)

            try:
                pages = extract_pages(
                    data, filename=filename, content_type=resolved_type
                )
                processed = process_pages(
                    pages, nlp_enabled=self.settings.document_nlp_enabled
                )
            except Exception as exc:  # noqa: BLE001 - recorded as a failed state
                document.status = "failed"
                document.failure_reason = str(exc)[:500]
                self._audit(
                    database,
                    identity,
                    "document.failed",
                    {"document_id": str(document.id), "reason": str(exc)[:200]},
                )
                database.flush()
                return self._summary(document)

            self._persist_processed(database, identity, document, processed)
            document.page_count = processed.page_count
            document.redaction_count = processed.redaction_count
            document.status = "awaiting_confirmation"
            self._audit(
                database,
                identity,
                "document.uploaded",
                {
                    "document_id": str(document.id),
                    "page_count": processed.page_count,
                    "redaction_count": processed.redaction_count,
                },
            )
            database.flush()
            return self._summary(document)

    def _persist_processed(
        self,
        database: OrmSession,
        identity: UserIdentity,
        document: Document,
        processed,
    ) -> None:
        dek = self._cipher.unwrap_dek(document.wrapped_dek)
        for page in processed.pages:
            database.add(
                DocumentPage(
                    tenant_id=identity.tenant_id,
                    user_id=identity.id,
                    document_id=document.id,
                    page_index=page.page_index,
                    redacted_text=page.redacted_text,
                )
            )
        for placeholder in processed.placeholders:
            database.add(
                DocumentPlaceholder(
                    tenant_id=identity.tenant_id,
                    user_id=identity.id,
                    document_id=document.id,
                    token=placeholder.token,
                    category=placeholder.category,
                    encrypted_value=self._cipher.encrypt(
                        placeholder.value.encode("utf-8"), dek
                    ),
                    occurrence_count=placeholder.occurrence_count,
                )
            )
        for redaction in processed.redactions:
            database.add(
                DocumentRedaction(
                    tenant_id=identity.tenant_id,
                    user_id=identity.id,
                    document_id=document.id,
                    page_index=redaction.page_index,
                    category=redaction.category,
                    token=redaction.token,
                    start_offset=redaction.start_offset,
                    end_offset=redaction.end_offset,
                )
            )

    def list(
        self,
        identity: UserIdentity,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[DocumentSummary]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            rows = database.scalars(
                select(Document)
                .order_by(Document.updated_at.desc(), Document.id.desc())
                .limit(limit)
                .offset(offset)
            )
            return [self._summary(row) for row in rows]

    def get_detail(
        self, identity: UserIdentity, document_id: UUID
    ) -> DocumentDetail:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            document = self._get_owned(database, document_id)
            pages = database.scalars(
                select(DocumentPage)
                .where(DocumentPage.document_id == document_id)
                .order_by(DocumentPage.page_index.asc())
            )
            placeholders = database.scalars(
                select(DocumentPlaceholder)
                .where(DocumentPlaceholder.document_id == document_id)
                .order_by(DocumentPlaceholder.token.asc())
            )
            redactions = database.scalars(
                select(DocumentRedaction)
                .where(DocumentRedaction.document_id == document_id)
                .order_by(
                    DocumentRedaction.page_index.asc(),
                    DocumentRedaction.start_offset.asc(),
                )
            )
            return DocumentDetail(
                summary=self._summary(document),
                pages=[
                    PageView(page_index=p.page_index, redacted_text=p.redacted_text)
                    for p in pages
                ],
                placeholders=[
                    PlaceholderView(
                        token=item.token,
                        category=item.category,
                        occurrence_count=item.occurrence_count,
                    )
                    for item in placeholders
                ],
                redactions=[
                    RedactionView(
                        page_index=item.page_index,
                        category=item.category,
                        token=item.token,
                        start_offset=item.start_offset,
                        end_offset=item.end_offset,
                    )
                    for item in redactions
                ],
            )

    def preview_original(
        self, identity: UserIdentity, document_id: UUID
    ) -> list[OriginalPage]:
        """Reconstruct the plaintext original for the owner (decrypted in memory)."""

        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            document = self._get_owned(database, document_id)
            object_key = document.original_object_key
            filename = document.filename
            content_type = document.content_type
            dek = self._cipher.unwrap_dek(document.wrapped_dek)
            self._audit(
                database,
                identity,
                "document.previewed",
                {"document_id": str(document_id)},
            )

        encrypted = self._store.get(object_key)
        data = self._cipher.decrypt(encrypted, dek)
        pages = extract_pages(data, filename=filename, content_type=content_type)
        return [
            OriginalPage(page_index=page.page_index, text=page.text) for page in pages
        ]

    def confirm(self, identity: UserIdentity, document_id: UUID) -> DocumentSummary:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            document = self._get_owned(database, document_id, lock=True)
            if document.status != "awaiting_confirmation":
                raise ValueError(
                    f"Document cannot be confirmed from status '{document.status}'"
                )
            document.status = "confirmed"
            document.confirmed_at = datetime.now(UTC)
            document.updated_at = datetime.now(UTC)
            self._audit(
                database,
                identity,
                "document.confirmed",
                {"document_id": str(document_id)},
            )
            database.flush()
            return self._summary(document)

    def delete(self, identity: UserIdentity, document_id: UUID) -> None:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            document = self._get_owned(database, document_id, lock=True)
            object_key = document.original_object_key
            database.delete(document)
            self._audit(
                database,
                identity,
                "document.deleted",
                {"document_id": str(document_id)},
            )
        # Only reached if the transaction committed: drop the encrypted blob too.
        self._store.delete(object_key)

    @staticmethod
    def _summary(document: Document) -> DocumentSummary:
        return DocumentSummary(
            id=document.id,
            filename=document.filename,
            content_type=document.content_type,
            byte_size=document.byte_size,
            status=document.status,
            page_count=document.page_count,
            redaction_count=document.redaction_count,
            failure_reason=document.failure_reason,
            created_at=document.created_at,
            updated_at=document.updated_at,
            confirmed_at=document.confirmed_at,
        )

    @staticmethod
    def _get_owned(
        database: OrmSession,
        document_id: UUID,
        *,
        lock: bool = False,
    ) -> Document:
        statement = select(Document).where(Document.id == document_id)
        if lock:
            statement = statement.with_for_update()
        document = database.scalar(statement)
        if document is None:
            raise DocumentNotFoundError
        return document

    @staticmethod
    def _audit(
        database: OrmSession,
        identity: UserIdentity,
        event_type: str,
        event_data: dict[str, object],
    ) -> None:
        database.add(
            AuditEvent(
                tenant_id=identity.tenant_id,
                user_id=identity.id,
                event_type=event_type,
                event_data=event_data,
            )
        )






