"""Text extraction from uploaded documents.

Real extractors handle PDF (PyMuPDF), DOCX (python-docx) and plain text so the
processing loop runs end to end locally. Scanned/image input, and PDFs with no
embedded text layer, fall back to a Mock OCR provider by default; a real OCR
engine can be dropped in behind the same interface without touching callers.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import PurePath


class UnsupportedDocumentError(Exception):
    """Raised when no extractor can handle the given content type/extension."""


@dataclass(frozen=True)
class ExtractedPage:
    page_index: int
    text: str


class MockOcrProvider:
    """Deterministic stand-in for a real OCR engine (default provider).

    Returns stable placeholder text derived from the input bytes so the
    pipeline and its tests are fully reproducible without ML dependencies.
    """

    def extract(self, blob: bytes) -> str:
        digest = hashlib.sha256(blob).hexdigest()[:12]
        return f"[OCR·mock] recognized-content ({len(blob)} bytes, {digest})"


_TEXT_TYPES = {"text/plain", "text/markdown"}
_DOCX_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_IMAGE_TYPES = {"image/png", "image/jpeg"}
_TEXT_EXTS = {".txt", ".md"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg"}


def _extract_pdf(data: bytes, ocr: MockOcrProvider) -> list[ExtractedPage]:
    import fitz  # PyMuPDF

    pages: list[ExtractedPage] = []
    with fitz.open(stream=data, filetype="pdf") as document:
        for index, page in enumerate(document):
            pages.append(ExtractedPage(page_index=index, text=page.get_text().strip()))
    if pages and all(not page.text for page in pages):
        # No embedded text layer: treat as scanned and route through OCR.
        return [ExtractedPage(page_index=0, text=ocr.extract(data))]
    return pages


def _extract_docx(data: bytes) -> list[ExtractedPage]:
    import io

    import docx

    document = docx.Document(io.BytesIO(data))
    text = "\n".join(
        paragraph.text for paragraph in document.paragraphs if paragraph.text
    )
    return [ExtractedPage(page_index=0, text=text)]


def _extract_text(data: bytes) -> list[ExtractedPage]:
    return [ExtractedPage(page_index=0, text=data.decode("utf-8", errors="replace"))]


def extract_pages(
    data: bytes,
    *,
    filename: str,
    content_type: str | None,
    ocr: MockOcrProvider | None = None,
) -> list[ExtractedPage]:
    """Extract ordered per-page text, dispatching by content type then extension."""

    ocr = ocr or MockOcrProvider()
    suffix = PurePath(filename).suffix.lower()

    if content_type in _TEXT_TYPES or suffix in _TEXT_EXTS:
        return _extract_text(data)
    if content_type == "application/pdf" or suffix == ".pdf":
        return _extract_pdf(data, ocr)
    if content_type == _DOCX_TYPE or suffix == ".docx":
        return _extract_docx(data)
    if content_type in _IMAGE_TYPES or suffix in _IMAGE_EXTS:
        return [ExtractedPage(page_index=0, text=ocr.extract(data))]

    raise UnsupportedDocumentError(content_type or suffix or "unknown")
