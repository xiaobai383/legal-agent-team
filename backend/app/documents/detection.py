"""Rules + checksum PII detection over extracted text.

Detection is deliberately precise: candidate patterns are confirmed by the
checksum validators so arbitrary digit runs (amounts, dates, durations) are not
flagged. Detectors run in priority order and never overlap, so an identity card
is never also reported as a bank card. NLP-based detection is a feature-flagged
extension point, off by default in this milestone.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.documents.validators import (
    is_valid_bank_card,
    is_valid_resident_id,
    is_valid_uscc,
)


@dataclass(frozen=True)
class DetectedSpan:
    category: str
    value: str
    start: int
    end: int


_RESIDENT_ID = re.compile(r"(?<![0-9A-Za-z])\d{17}[\dXx](?![0-9A-Za-z])")
_USCC = re.compile(r"(?<![0-9A-Za-z])[0-9A-Z]{18}(?![0-9A-Za-z])")
_BANK_CARD = re.compile(r"(?<!\d)\d{13,19}(?!\d)")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

_Detector = tuple[str, re.Pattern[str], Callable[[str], bool] | None]

# Priority order: validated fixed-format identifiers first, so their ranges are
# claimed before the broader bank-card pattern can double-count them.
_DETECTORS: tuple[_Detector, ...] = (
    ("resident_id", _RESIDENT_ID, is_valid_resident_id),
    ("uscc", _USCC, is_valid_uscc),
    ("bank_card", _BANK_CARD, is_valid_bank_card),
    ("phone", _PHONE, None),
    ("email", _EMAIL, None),
)


def _overlaps(start: int, end: int, occupied: list[tuple[int, int]]) -> bool:
    return any(start < taken_end and taken_start < end for taken_start, taken_end in occupied)


def detect_pii(text: str, *, nlp_enabled: bool = False) -> list[DetectedSpan]:
    spans: list[DetectedSpan] = []
    occupied: list[tuple[int, int]] = []

    for category, pattern, validate in _DETECTORS:
        for match in pattern.finditer(text):
            start, end = match.start(), match.end()
            if _overlaps(start, end, occupied):
                continue
            value = match.group()
            if validate is not None and not validate(value):
                continue
            spans.append(DetectedSpan(category=category, value=value, start=start, end=end))
            occupied.append((start, end))

    if nlp_enabled:  # pragma: no cover - feature-flagged off in M3
        spans.extend(_detect_with_nlp(text, occupied))

    spans.sort(key=lambda span: span.start)
    return spans


def _detect_with_nlp(
    text: str, occupied: list[tuple[int, int]]
) -> list[DetectedSpan]:  # pragma: no cover - feature-flagged off in M3
    """Extension point for NLP entity detection (names, addresses, orgs).

    Intentionally returns nothing until a model is wired in behind the
    ``document_nlp_enabled`` flag; rules + checksums carry detection in M3.
    """

    return []
