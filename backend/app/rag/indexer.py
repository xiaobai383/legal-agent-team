"""Indexing helpers: redacted-document chunking and corpus record IDs."""

from __future__ import annotations

from typing import Sequence
from uuid import UUID, uuid5


DOCUMENT_CHUNK_NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
CORPUS_CHUNK_NAMESPACE = UUID("7ba7b810-9dad-11d1-80b4-00c04fd430c8")


def chunk_redacted_text(
    text: str,
    *,
    max_chars: int,
    overlap: int,
) -> list[str]:
    """Split redacted page text into overlapping chunks (empty text → [])."""
    normalized = text.strip()
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [normalized]
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(start + max_chars, len(normalized))
        chunks.append(normalized[start:end])
        if end == len(normalized):
            break
        start = max(start + max_chars - overlap, end - overlap)
    return chunks


def corpus_record_hash(title: str, version: str, article_no: str) -> str:
    return uuid5(
        CORPUS_CHUNK_NAMESPACE, f"{title}:{version}:{article_no}"
    ).hex


def corpus_chunk_id(
    tenant_id: UUID,
    title: str,
    version: str,
    article_no: str,
) -> UUID:
    return uuid5(
        CORPUS_CHUNK_NAMESPACE, f"{tenant_id}:{title}:{version}:{article_no}"
    )


def document_chunk_id(
    session_id: UUID,
    document_id: UUID,
    page_index: int,
    chunk_index: int,
) -> UUID:
    return uuid5(
        DOCUMENT_CHUNK_NAMESPACE,
        f"{session_id}:{document_id}:{page_index}:{chunk_index}",
    )


def iter_corpus_files(corpus_dir, knowledge_dir=None):
    """Yield candidate corpus text files, preferring the legacy knowledge dir."""
    import pathlib

    candidates: list[pathlib.Path] = []
    if corpus_dir is not None:
        root = pathlib.Path(corpus_dir)
        if root.is_dir():
            candidates.extend(sorted(root.glob("*.txt")))
    if knowledge_dir is not None:
        root = pathlib.Path(knowledge_dir)
        if root.is_dir():
            candidates.extend(sorted(root.glob("*.txt")))
    seen: set[str] = set()
    for candidate in candidates:
        if candidate.name in seen:
            continue
        seen.add(candidate.name)
        yield candidate


def chunk_document_pages(
    pages: Sequence[tuple[int, str]],
    *,
    session_id: UUID,
    document_id: UUID,
    max_chars: int,
    overlap: int,
) -> list[dict]:
    """Turn (page_index, redacted_text) pairs into vector-store chunks."""
    chunks: list[dict] = []
    for page_index, redacted_text in pages:
        pieces = chunk_redacted_text(
            redacted_text, max_chars=max_chars, overlap=overlap
        )
        for chunk_index, piece in enumerate(pieces):
            chunks.append(
                {
                    "id": document_chunk_id(
                        session_id, document_id, page_index, chunk_index
                    ),
                    "page_index": page_index,
                    "chunk_index": chunk_index,
                    "redacted_text": piece,
                }
            )
    return chunks
