"""Qdrant-backed vector store for the legal corpus and user documents.

Two separate collections keep law citations and per-session redacted document
chunks apart. User chunks are always filtered by tenant/user/session so the
same file uploaded by different users never leaks across sessions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence
from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client import models as qdrant_models


@dataclass(frozen=True)
class SearchHit:
    id: UUID
    score: float
    payload: Mapping[str, Any]


class QdrantVectorStore:
    """Thin wrapper: in-memory backend for tests, HTTP backend in production."""

    def __init__(
        self,
        url: str = "http://localhost:6333",
        *,
        dim: int = 1024,
        corpus_collection: str = "legal_corpus",
        documents_collection: str = "legal_user_documents",
        search_limit: int = 50,
    ) -> None:
        self.corpus_collection = corpus_collection
        self.documents_collection = documents_collection
        self.search_limit = search_limit
        if url == ":memory:":
            self.client = QdrantClient(":memory:")
        else:
            self.client = QdrantClient(url=url)
        for collection in (corpus_collection, documents_collection):
            if not self.client.collection_exists(collection):
                self.client.create_collection(
                collection,
                vectors_config={
                    "dense": qdrant_models.VectorParams(
                        size=dim,
                        distance=qdrant_models.Distance.COSINE,
                    )
                },
                sparse_vectors_config={
                    "sparse": qdrant_models.SparseVectorParams()
                },
            )

    def collection_exists(self, collection: str) -> bool:
        return self.client.collection_exists(collection)

    def delete_collection(self, collection: str) -> None:
        self.client.delete_collection(collection)

    def upsert_corpus(self, chunks: Sequence[Mapping[str, Any]]) -> None:
        self._upsert(self.corpus_collection, chunks)

    def upsert_documents(self, chunks: Sequence[Mapping[str, Any]]) -> None:
        self._upsert(self.documents_collection, chunks)

    def _upsert(
        self, collection: str, chunks: Sequence[Mapping[str, Any]]
    ) -> None:
        if not chunks:
            return
        points = [
            qdrant_models.PointStruct(
                id=chunk["id"],
                vector={
                    "dense": chunk["dense"],
                    "sparse": qdrant_models.SparseVector(
                        indices=list(chunk["sparse"].keys()),
                        values=list(chunk["sparse"].values()),
                    ),
                },
                payload=dict(chunk["payload"]),
            )
            for chunk in chunks
        ]
        self.client.upsert(collection, points=points)

    def search_corpus(
        self,
        *,
        dense: list[float],
        sparse: dict[int, float],
        limit: int,
    ) -> list[SearchHit]:
        scope_filter = qdrant_models.Filter(
            must=[
                qdrant_models.FieldCondition(
                    key="scope",
                    match=qdrant_models.MatchValue(value="legal_corpus"),
                )
            ]
        )
        return self._hybrid_search(self.corpus_collection, dense, sparse, limit, scope_filter)

    def search_documents(
        self,
        *,
        dense: list[float],
        sparse: dict[int, float],
        tenant_id: UUID,
        user_id: UUID,
        session_id: UUID,
        limit: int,
    ) -> list[SearchHit]:
        scope_filter = qdrant_models.Filter(
            must=[
                qdrant_models.FieldCondition(
                    key="scope",
                    match=qdrant_models.MatchValue(value="user_document"),
                ),
                qdrant_models.FieldCondition(
                    key="tenant_id",
                    match=qdrant_models.MatchValue(value=str(tenant_id)),
                ),
                qdrant_models.FieldCondition(
                    key="user_id",
                    match=qdrant_models.MatchValue(value=str(user_id)),
                ),
                qdrant_models.FieldCondition(
                    key="session_id",
                    match=qdrant_models.MatchValue(value=str(session_id)),
                ),
            ]
        )
        return self._hybrid_search(
            self.documents_collection, dense, sparse, limit, scope_filter
        )

    def _hybrid_search(
        self,
        collection: str,
        dense: list[float],
        sparse: dict[int, float],
        limit: int,
        scope_filter: qdrant_models.Filter,
    ) -> list[SearchHit]:
        dense_ranking = self.client.query_points(
            collection,
            query=qdrant_models.NearestQuery(nearest=dense),
            using="dense",
            limit=self.search_limit,
            query_filter=scope_filter,
        ).points
        sparse_ranking = self.client.query_points(
            collection,
            query=qdrant_models.NearestQuery(
                nearest=qdrant_models.SparseVector(
                    indices=list(sparse.keys()),
                    values=list(sparse.values()),
                )
            ),
            using="sparse",
            limit=self.search_limit,
            query_filter=scope_filter,
        ).points
        merged: dict[str, SearchHit] = {}
        for point in dense_ranking:
            merged[point.id] = SearchHit(
                id=UUID(point.id), score=point.score, payload=point.payload
            )
        for point in sparse_ranking:
            merged.setdefault(
                point.id,
                SearchHit(
                    id=UUID(point.id), score=point.score, payload=point.payload
                ),
            )
        ordered = [merged[point.id] for point in dense_ranking]
        for point in sparse_ranking:
            if point.id not in merged:
                ordered.append(merged[point.id])
        return ordered[:limit]

    def existing_document_ids(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        session_id: UUID,
    ) -> set[UUID]:
        scope_filter = qdrant_models.Filter(
            must=[
                qdrant_models.FieldCondition(
                    key="scope",
                    match=qdrant_models.MatchValue(value="user_document"),
                ),
                qdrant_models.FieldCondition(
                    key="tenant_id",
                    match=qdrant_models.MatchValue(value=str(tenant_id)),
                ),
                qdrant_models.FieldCondition(
                    key="user_id",
                    match=qdrant_models.MatchValue(value=str(user_id)),
                ),
                qdrant_models.FieldCondition(
                    key="session_id",
                    match=qdrant_models.MatchValue(value=str(session_id)),
                ),
            ]
        )
        collected: set[UUID] = set()
        offset: str | None = None
        while True:
            page = self.client.scroll(
                self.documents_collection,
                scroll_filter=scope_filter,
                limit=100,
                offset=offset,
                with_payload=False,
            )
            for point in page[0]:
                collected.add(UUID(point.id))
            next_offset = page[1]
            if next_offset is None:
                break
            offset = next_offset
        return collected
