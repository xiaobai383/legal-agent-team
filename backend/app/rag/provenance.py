"""Content hashing and programmatic chunk verification for result provenance.

Every retrieval result must carry provenance fields (chunk id, source, page or
article number, relevance, content hash). The verifiers below are pure
functions so forged article numbers and wrong content hashes are detected
deterministically — tampered chunks are dropped or marked.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping


def content_sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    reason: str | None = None

    def __bool__(self) -> bool:
        return self.valid


def verify_document_chunk(chunk: Mapping[str, Any]) -> VerificationResult:
    text = chunk.get("redacted_text") or ""
    declared_hash = chunk.get("content_hash")
    if not declared_hash or content_sha256(text) != declared_hash:
        return VerificationResult(False, "content hash mismatch")
    return VerificationResult(True)


def verify_corpus_chunk(
    chunk: Mapping[str, Any],
    record: Any | None,
) -> VerificationResult:
    if record is None:
        return VerificationResult(False, "corpus record not found")
    declared_hash = chunk.get("content_hash")
    content = chunk.get("content") or ""
    if not declared_hash or content_sha256(content) != declared_hash:
        return VerificationResult(False, "content hash mismatch")
    if str(record.article_no) != str(chunk.get("article_no")):
        return VerificationResult(False, "article number mismatch")
    if str(record.title) != str(chunk.get("title")):
        return VerificationResult(False, "title mismatch")
    return VerificationResult(True)
