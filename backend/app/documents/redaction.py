"""Stable, reversible redaction of detected PII spans.

Each distinct value gets one labeled placeholder within a document (同值同占位),
so the redacted text stays readable and the value↔token map lets an authorized
owner reconstruct the original. Placeholders are numbered per category in order
of first appearance. A :class:`PlaceholderAllocator` can be shared across the
pages of one document so the same value keeps the same token everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.documents.detection import DetectedSpan


CATEGORY_LABELS: dict[str, str] = {
    "resident_id": "身份证",
    "bank_card": "银行卡",
    "uscc": "统一社会信用代码",
    "phone": "电话",
    "email": "邮箱",
}


@dataclass(frozen=True)
class Placeholder:
    token: str
    category: str
    value: str


@dataclass(frozen=True)
class RedactionOccurrence:
    """One redacted span, positioned against the original (pre-redaction) text."""

    category: str
    token: str
    start: int
    end: int


@dataclass(frozen=True)
class RedactionResult:
    redacted_text: str
    placeholders: list[Placeholder]
    occurrences: list[RedactionOccurrence] = field(default_factory=list)


class PlaceholderAllocator:
    """Assigns stable, per-category numbered tokens to distinct values.

    Shared across a document's pages so identical values map to one token
    document-wide. ``placeholders`` preserves first-appearance order.
    """

    def __init__(self) -> None:
        self._tokens: dict[tuple[str, str], Placeholder] = {}
        self._counters: dict[str, int] = {}
        self.placeholders: list[Placeholder] = []

    def allocate(self, category: str, value: str) -> tuple[Placeholder, bool]:
        """Return the placeholder for ``(category, value)`` and whether it is new."""

        key = (category, value)
        existing = self._tokens.get(key)
        if existing is not None:
            return existing, False
        label = CATEGORY_LABELS.get(category, category)
        self._counters[category] = self._counters.get(category, 0) + 1
        placeholder = Placeholder(
            token=f"【{label}_{self._counters[category]}】",
            category=category,
            value=value,
        )
        self._tokens[key] = placeholder
        self.placeholders.append(placeholder)
        return placeholder, True


def redact_text(
    text: str,
    spans: list[DetectedSpan],
    *,
    allocator: PlaceholderAllocator | None = None,
) -> RedactionResult:
    """Replace detected spans with stable tokens.

    Pass a shared ``allocator`` to keep tokens consistent across multiple pages;
    when omitted, a fresh allocator scopes the tokens to this single call. The
    returned ``placeholders`` are those newly created during this call, in
    first-appearance order; ``occurrences`` carry each replaced span's original
    offsets for building an audit trail.
    """

    allocator = allocator or PlaceholderAllocator()
    ordered = sorted(spans, key=lambda span: span.start)

    created: list[Placeholder] = []
    occurrences: list[RedactionOccurrence] = []
    pieces: list[str] = []
    cursor = 0
    for span in ordered:
        if span.start < cursor:
            # Detection guarantees non-overlap; skip defensively if violated.
            continue
        placeholder, is_new = allocator.allocate(span.category, span.value)
        if is_new:
            created.append(placeholder)
        pieces.append(text[cursor : span.start])
        pieces.append(placeholder.token)
        occurrences.append(
            RedactionOccurrence(
                category=span.category,
                token=placeholder.token,
                start=span.start,
                end=span.end,
            )
        )
        cursor = span.end
    pieces.append(text[cursor:])

    return RedactionResult(
        redacted_text="".join(pieces),
        placeholders=created,
        occurrences=occurrences,
    )
