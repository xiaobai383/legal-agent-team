"""Synchronous parse → detect → redact pipeline for one document.

This is the pure, side-effect-free core of the state machine: it turns the
extracted pages into redacted pages plus a document-wide, stable placeholder
map and a positioned redaction trail. It never touches the database, storage,
or encryption — the service layer owns persistence and envelope encryption so
this stays trivially testable and reusable.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.documents.detection import detect_pii
from app.documents.extraction import ExtractedPage
from app.documents.redaction import PlaceholderAllocator, redact_text


@dataclass(frozen=True)
class ProcessedPage:
    page_index: int
    redacted_text: str


@dataclass(frozen=True)
class ProcessedPlaceholder:
    token: str
    category: str
    value: str
    occurrence_count: int


@dataclass(frozen=True)
class ProcessedRedaction:
    page_index: int
    category: str
    token: str
    start_offset: int
    end_offset: int


@dataclass(frozen=True)
class ProcessedDocument:
    pages: list[ProcessedPage]
    placeholders: list[ProcessedPlaceholder]
    redactions: list[ProcessedRedaction]

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def redaction_count(self) -> int:
        return len(self.redactions)


def process_pages(
    pages: list[ExtractedPage],
    *,
    nlp_enabled: bool = False,
) -> ProcessedDocument:
    """Detect and redact PII across ``pages`` with document-wide stable tokens."""

    allocator = PlaceholderAllocator()
    processed_pages: list[ProcessedPage] = []
    redactions: list[ProcessedRedaction] = []
    occurrence_counts: dict[str, int] = {}

    for page in sorted(pages, key=lambda item: item.page_index):
        spans = detect_pii(page.text, nlp_enabled=nlp_enabled)
        result = redact_text(page.text, spans, allocator=allocator)
        processed_pages.append(
            ProcessedPage(page_index=page.page_index, redacted_text=result.redacted_text)
        )
        for occurrence in result.occurrences:
            occurrence_counts[occurrence.token] = (
                occurrence_counts.get(occurrence.token, 0) + 1
            )
            redactions.append(
                ProcessedRedaction(
                    page_index=page.page_index,
                    category=occurrence.category,
                    token=occurrence.token,
                    start_offset=occurrence.start,
                    end_offset=occurrence.end,
                )
            )

    placeholders = [
        ProcessedPlaceholder(
            token=placeholder.token,
            category=placeholder.category,
            value=placeholder.value,
            occurrence_count=occurrence_counts.get(placeholder.token, 0),
        )
        for placeholder in allocator.placeholders
    ]

    return ProcessedDocument(
        pages=processed_pages,
        placeholders=placeholders,
        redactions=redactions,
    )
