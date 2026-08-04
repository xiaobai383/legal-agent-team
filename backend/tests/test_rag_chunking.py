"""Unit tests for redacted-text chunking and corpus record hashing helpers."""

from app.rag.indexer import chunk_redacted_text, corpus_record_hash


def test_chunk_redacted_text_splits_long_pages_with_overlap():
    page = "红".join(["内容" * 10] * 200)
    chunks = chunk_redacted_text(page, max_chars=200, overlap=40)
    assert len(chunks) > 1
    assert all(len(chunk) <= 200 for chunk in chunks)
    for previous, following in zip(chunks, chunks[1:]):
        assert previous[-40:] == following[:40]


def test_chunk_redacted_text_keeps_short_text_single_chunk():
    assert chunk_redacted_text("短文本", max_chars=200, overlap=40) == ["短文本"]


def test_chunk_redacted_text_rejects_empty_input():
    assert chunk_redacted_text("", max_chars=200, overlap=40) == []


def test_corpus_record_hash_is_stable():
    first = corpus_record_hash("中华人民共和国劳动法", "2018-12-29", "第一条")
    second = corpus_record_hash("中华人民共和国劳动法", "2018-12-29", "第一条")
    different = corpus_record_hash("中华人民共和国劳动法", "2018-12-29", "第二条")
    assert first == second
    assert first != different
    assert len(first) == 32
