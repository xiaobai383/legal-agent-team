"""Unit tests for text extraction and the OCR provider (no database)."""

import io

import pytest

from app.documents.extraction import (
    ExtractedPage,
    MockOcrProvider,
    UnsupportedDocumentError,
    extract_pages,
)


def _pdf_bytes(pages: list[str]) -> bytes:
    import fitz  # PyMuPDF

    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text)
    data = document.tobytes()
    document.close()
    return data


def _docx_bytes(paragraphs: list[str]) -> bytes:
    import docx

    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_plain_text_passthrough_is_single_page():
    pages = extract_pages(
        b"contract body \xe5\x90\x88\xe5\x90\x8c",
        filename="note.txt",
        content_type="text/plain",
    )

    assert pages == [ExtractedPage(page_index=0, text="contract body 合同")]


def test_pdf_text_is_extracted_per_page():
    data = _pdf_bytes(["first page 一", "second page 二"])

    pages = extract_pages(data, filename="deed.pdf", content_type="application/pdf")

    assert [page.page_index for page in pages] == [0, 1]
    assert "first page" in pages[0].text
    assert "second page" in pages[1].text


def test_docx_paragraphs_are_extracted():
    data = _docx_bytes(["party A", "party B 乙方"])

    pages = extract_pages(
        data,
        filename="agreement.docx",
        content_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
    )

    joined = "\n".join(page.text for page in pages)
    assert "party A" in joined
    assert "乙方" in joined


def test_image_input_falls_back_to_ocr_provider():
    pages = extract_pages(
        b"\x89PNG\r\n\x1a\n-not-a-real-image",
        filename="scan.png",
        content_type="image/png",
    )

    # The Mock OCR provider yields deterministic placeholder text.
    assert len(pages) == 1
    assert pages[0].text


def test_mock_ocr_provider_is_deterministic():
    provider = MockOcrProvider()
    blob = b"same-bytes"

    assert provider.extract(blob) == provider.extract(blob)


def test_extension_dispatch_without_content_type():
    data = _pdf_bytes(["only page"])

    pages = extract_pages(data, filename="scan.PDF", content_type=None)

    assert "only page" in pages[0].text


def test_unsupported_type_raises():
    with pytest.raises(UnsupportedDocumentError):
        extract_pages(b"data", filename="archive.zip", content_type="application/zip")
