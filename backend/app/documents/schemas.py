"""Public schemas for the secure document processing API.

Detail responses expose only redacted text, stable placeholder tokens and the
positioned redaction trail — never the plaintext PII values. The original text
is reconstructed on demand for the owner through a dedicated endpoint.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class DocumentSummaryResponse(BaseModel):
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


class DocumentListResponse(BaseModel):
    items: list[DocumentSummaryResponse]


class DocumentPageResponse(BaseModel):
    page_index: int
    redacted_text: str


class DocumentPlaceholderResponse(BaseModel):
    token: str
    category: str
    occurrence_count: int


class DocumentRedactionResponse(BaseModel):
    page_index: int
    category: str
    token: str
    start_offset: int
    end_offset: int


class DocumentDetailResponse(DocumentSummaryResponse):
    pages: list[DocumentPageResponse]
    placeholders: list[DocumentPlaceholderResponse]
    redactions: list[DocumentRedactionResponse]


class OriginalPageResponse(BaseModel):
    page_index: int
    text: str


class OriginalPreviewResponse(BaseModel):
    id: UUID
    pages: list[OriginalPageResponse]
