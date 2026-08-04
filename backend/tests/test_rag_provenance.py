"""Unit tests for provenance hashing and chunk verification (milestone 4)."""

from dataclasses import dataclass
from uuid import uuid4

import pytest

from app.rag.provenance import (
    VerificationResult,
    content_sha256,
    verify_corpus_chunk,
    verify_document_chunk,
)


@dataclass(frozen=True)
class CorpusRecordStub:
    id: object
    title: str
    article_no: str
    content_hash: str


def test_content_sha256_is_hex_sha256():
    digest = content_sha256("第一条 制定本法。")
    assert len(digest) == 64
    assert content_sha256("第一条 制定本法。") == digest
    assert content_sha256("第一条 制定本法。 ") != digest


def test_verify_document_chunk_accepts_unchanged_redacted_text():
    text = "【姓名】与【公司名称】签订劳动合同"
    chunk = {"content_hash": content_sha256(text), "redacted_text": text}
    result = verify_document_chunk(chunk)
    assert result.valid is True


def test_verify_document_chunk_rejects_tampered_text():
    text = "【姓名】与【公司名称】签订劳动合同"
    chunk = {"content_hash": content_sha256(text), "redacted_text": "被篡改的文本"}
    result = verify_document_chunk(chunk)
    assert result.valid is False
    assert "hash" in result.reason


def test_verify_corpus_chunk_accepts_matching_record():
    record = CorpusRecordStub(
        id=uuid4(), title="中华人民共和国劳动法", article_no="第一条",
        content_hash="ignored",
    )
    chunk = {
        "record_id": str(record.id),
        "title": "中华人民共和国劳动法",
        "article_no": "第一条",
        "content": "为了保护劳动者的合法权益，制定本法。",
        "content_hash": content_sha256("为了保护劳动者的合法权益，制定本法。"),
    }
    result = verify_corpus_chunk(chunk, record)
    assert result.valid is True


def test_verify_corpus_chunk_rejects_forged_article_number():
    record = CorpusRecordStub(
        id=uuid4(), title="中华人民共和国劳动法", article_no="第十条",
        content_hash="ignored",
    )
    chunk = {
        "record_id": str(record.id),
        "title": "中华人民共和国劳动法",
        "article_no": "第一条",
        "content": "为了保护劳动者的合法权益，制定本法。",
        "content_hash": content_sha256("为了保护劳动者的合法权益，制定本法。"),
    }
    result = verify_corpus_chunk(chunk, record)
    assert result.valid is False
    assert "article" in result.reason


def test_verify_corpus_chunk_rejects_wrong_content_hash():
    record = CorpusRecordStub(
        id=uuid4(), title="中华人民共和国劳动法", article_no="第一条",
        content_hash="ignored",
    )
    chunk = {
        "record_id": str(record.id),
        "title": "中华人民共和国劳动法",
        "article_no": "第一条",
        "content": "被篡改的法条内容",
        "content_hash": content_sha256("正确的法条内容"),
    }
    result = verify_corpus_chunk(chunk, record)
    assert result.valid is False
    assert "hash" in result.reason


def test_verify_corpus_chunk_rejects_missing_record():
    chunk = {"record_id": str(uuid4()), "title": "x", "article_no": "第一条",
             "content": "内容", "content_hash": content_sha256("内容")}
    result = verify_corpus_chunk(chunk, None)
    assert result.valid is False
    assert "record" in result.reason


def test_verification_result_carries_scope():
    assert VerificationResult(valid=False, reason="hash mismatch").reason
