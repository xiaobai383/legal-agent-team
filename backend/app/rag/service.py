"""RAG retrieval service: search, corpus import and session indexing.

All database access goes through ``database_transaction`` (tenant/user RLS),
and every Qdrant query is filtered by tenant/user/session. Only confirmed,
already-redacted document pages are indexed — plaintext never enters the
vector store. Result provenance is verified programmatically before returning.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.auth.service import UserIdentity
from app.config import Settings
from app.db.models import Document, DocumentPage, LegalCorpusRecord
from app.db.session import database_transaction
from app.rag.encoders import TextEncoder, TextReranker
from app.rag.fusion import fuse_rrf
from app.rag.indexer import (
    chunk_document_pages,
    corpus_chunk_id,
    iter_corpus_files,
)
from app.rag.parsing import parse_corpus_text
from app.rag.provenance import (
    VerificationResult,
    verify_corpus_chunk,
    verify_document_chunk,
)
from app.rag.vectorstore import QdrantVectorStore, SearchHit


class SessionOwnershipError(Exception):
    pass


class AdminRequiredError(Exception):
    pass


@dataclass(frozen=True)
class SearchItem:
    chunk_id: str
    source_type: str
    source: str
    page_or_article: str
    relevance: float
    content_hash: str
    verification: VerificationResult
    expired: bool


class RagService:
    def __init__(
        self,
        session_factory: sessionmaker[OrmSession],
        settings: Settings,
        vector_store: QdrantVectorStore,
        encoder: TextEncoder,
        reranker: TextReranker,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.store = vector_store
        self.encoder = encoder
        self.reranker = reranker

    # -- corpus administration -------------------------------------------------

    def import_corpus_text(
        self,
        identity: UserIdentity,
        *,
        source: str,
        text: str | bytes,
        effective_date: date | None = None,
        expiry_date: date | None = None,
    ) -> int:
        """Parse one law text, persist its article records and index them."""
        law = parse_corpus_text(text, source=source)
        resolved_effective = effective_date or law.effective_date
        chunks: list[dict] = []
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            for article in law.articles:
                record = LegalCorpusRecord(
                    tenant_id=identity.tenant_id,
                    user_id=identity.id,
                    title=law.title,
                    agency=law.agency,
                    region=law.region,
                    effective_date=resolved_effective,
                    expiry_date=expiry_date,
                    version=law.version,
                    article_no=article.article_no,
                    source=law.source,
                    content=article.content,
                    content_hash=article.content_hash,
                )
                database.add(record)
                database.flush()
                chunks.append(self._corpus_chunk(identity, record, article.content))
        self.store.upsert_corpus(chunks)
        return len(chunks)

    def reindex_corpus_directory(
        self,
        identity: UserIdentity,
        *,
        corpus_dir: str | None = None,
        knowledge_dir: str | None = None,
    ) -> dict[str, int]:
        total_chunks = 0
        indexed_files = 0
        for path in iter_corpus_files(corpus_dir, knowledge_dir):
            data = path.read_bytes()
            try:
                chunk_count = self.import_corpus_text(
                    identity, source=str(path), text=data
                )
            except ValueError:
                continue
            total_chunks += chunk_count
            indexed_files += 1
        return {"files": indexed_files, "chunks": total_chunks}

    def list_versions(
        self,
        identity: UserIdentity,
    ) -> list[dict[str, object]]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            rows = database.execute(
                select(
                    LegalCorpusRecord.title,
                    LegalCorpusRecord.version,
                    LegalCorpusRecord.effective_date,
                    LegalCorpusRecord.expiry_date,
                    func.count(LegalCorpusRecord.id).label("article_count"),
                )
                .group_by(
                    LegalCorpusRecord.title,
                    LegalCorpusRecord.version,
                    LegalCorpusRecord.effective_date,
                    LegalCorpusRecord.expiry_date,
                )
                .order_by(LegalCorpusRecord.title.asc(), LegalCorpusRecord.version.desc())
            ).all()
            return [
                {
                    "title": row.title,
                    "version": row.version,
                    "effective_date": (
                        row.effective_date.isoformat()
                        if row.effective_date is not None
                        else None
                    ),
                    "expiry_date": (
                        row.expiry_date.isoformat()
                        if row.expiry_date is not None
                        else None
                    ),
                    "article_count": row.article_count,
                }
                for row in rows
            ]

    # -- user document indexing -------------------------------------------------

    def index_session_documents(
        self,
        identity: UserIdentity,
        session_id: UUID,
    ) -> int:
        """Index confirmed, redacted documents of this session (idempotent)."""
        existing = self.store.existing_document_ids(
            tenant_id=identity.tenant_id,
            user_id=identity.id,
            session_id=session_id,
        )
        chunks: list[dict] = []
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            documents = database.scalars(
                select(Document).where(
                    Document.status == "confirmed",
                    Document.user_id == identity.id,
                )
            ).all()
            for document in documents:
                pages = database.scalars(
                    select(DocumentPage)
                    .where(DocumentPage.document_id == document.id)
                    .order_by(DocumentPage.page_index.asc())
                ).all()
                for chunk in chunk_document_pages(
                    [(page.page_index, page.redacted_text) for page in pages],
                    session_id=session_id,
                    document_id=document.id,
                    max_chars=self.settings.rag_chunk_chars,
                    overlap=self.settings.rag_chunk_overlap,
                ):
                    if chunk["id"] in existing:
                        continue
                    chunks.append(
                        self._document_chunk(identity, session_id, document, chunk)
                    )
        if chunks:
            self.store.upsert_documents(chunks)
        return len(chunks)

    # -- search ------------------------------------------------------------------

    def search(
        self,
        identity: UserIdentity,
        session_id: UUID,
        query: str,
        *,
        top_k: int = 8,
    ) -> list[SearchItem]:
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("Search query cannot be empty")
        self._assert_session_owned(identity, session_id)
        self.index_session_documents(identity, session_id)

        dense = self.encoder.encode_dense([normalized_query])[0]
        sparse = self.encoder.encode_sparse([normalized_query])[0]

        corpus_hits = self.store.search_corpus(
            dense=dense, sparse=sparse, limit=self.settings.rag_search_fetch
        )
        document_hits = self.store.search_documents(
            dense=dense,
            sparse=sparse,
            tenant_id=identity.tenant_id,
            user_id=identity.id,
            session_id=session_id,
            limit=self.settings.rag_search_fetch,
        )

        # RRF fusion across the two collections, then one rerank pass over all
        # candidates so corpus and document hits compete on the same score.
        corpus_ranking = [str(hit.id) for hit in corpus_hits]
        document_ranking = [str(hit.id) for hit in document_hits]
        fused = fuse_rrf(
            corpus_ranking, document_ranking, k=self.settings.rag_rrf_k
        )
        candidates: dict[UUID, SearchHit] = {
            hit.id: hit for hit in corpus_hits + document_hits
        }
        passages = [candidates[UUID(identifier)].payload.get("content")
                    or candidates[UUID(identifier)].payload.get("redacted_text")
                    or "" for identifier in fused]
        scores = self.reranker.rerank(normalized_query, passages)
        scored = {
            UUID(identifier): score
            for identifier, score in zip(fused, scores)
        }

        today = datetime.now(UTC).date()
        return self._build_items(
            identity,
            corpus_hits,
            document_hits,
            scored,
            today,
            top_k,
        )

    def _build_items(
        self,
        identity: UserIdentity,
        corpus_hits: list[SearchHit],
        document_hits: list[SearchHit],
        scored: dict[UUID, float],
        today: date,
        top_k: int,
    ) -> list[SearchItem]:
        corpus_records: dict[str, LegalCorpusRecord | None] = {}
        record_ids = [str(hit.payload.get("record_id")) for hit in corpus_hits]
        if record_ids:
            with database_transaction(
                self.session_factory, identity.tenant_id, identity.id
            ) as database:
                for record in database.scalars(
                    select(LegalCorpusRecord).where(
                        LegalCorpusRecord.id.in_(record_ids)
                    )
                ):
                    corpus_records[str(record.id)] = record
                for record_id in record_ids:
                    corpus_records.setdefault(record_id, None)

        selected = sorted(
            scored.items(),
            key=lambda item: item[1],
            reverse=True,
        )[:top_k]

        items: list[SearchItem] = []
        for chunk_id, score in selected:
            hit = next(
                (
                    candidate
                    for candidate in corpus_hits + document_hits
                    if candidate.id == chunk_id
                ),
                None,
            )
            if hit is None:
                continue
            verification: VerificationResult
            if hit.payload.get("scope") == "legal_corpus":
                verification = verify_corpus_chunk(
                    hit.payload, corpus_records.get(str(hit.payload.get("record_id")))
                )
                if self._is_expired(hit.payload, today):
                    downgraded = score * self.settings.rag_expired_multiplier
                    expired = True
                else:
                    downgraded = score
                    expired = False
                items.append(
                    SearchItem(
                        chunk_id=str(chunk_id),
                        source_type="legal_corpus",
                        source=f"{hit.payload.get('title')}（{hit.payload.get('version')}）",
                        page_or_article=str(hit.payload.get("article_no")),
                        relevance=downgraded,
                        content_hash=str(hit.payload.get("content_hash")),
                        verification=verification,
                        expired=expired,
                    )
                )
            else:
                verification = verify_document_chunk(hit.payload)
                items.append(
                    SearchItem(
                        chunk_id=str(chunk_id),
                        source_type="user_document",
                        source=str(hit.payload.get("document_id")),
                        page_or_article=str(hit.payload.get("page_index")),
                        relevance=score,
                        content_hash=str(hit.payload.get("content_hash")),
                        verification=verification,
                        expired=False,
                    )
                )
        return items

    # -- internals ----------------------------------------------------------------

    def _assert_session_owned(
        self, identity: UserIdentity, session_id: UUID
    ) -> None:
        from app.db.models import Session as LegalSession

        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            owns = database.scalar(
                select(func.count(LegalSession.id)).where(
                    LegalSession.id == session_id
                )
            )
        if not owns:
            raise SessionOwnershipError

    @staticmethod
    def _is_expired(payload: dict, today: date) -> bool:
        expiry = payload.get("expiry_date")
        if not expiry:
            return False
        try:
            expiry_date = date.fromisoformat(str(expiry))
        except ValueError:
            return False
        return expiry_date < today

    def _corpus_chunk(
        self,
        identity: UserIdentity,
        record: LegalCorpusRecord,
        content: str,
    ) -> dict:
        dense = self.encoder.encode_dense([content])[0]
        sparse = self.encoder.encode_sparse([content])[0]
        return {
            "id": corpus_chunk_id(
                identity.tenant_id, record.title, record.version, record.article_no
            ),
            "dense": dense,
            "sparse": sparse,
            "payload": {
                "scope": "legal_corpus",
                "record_id": str(record.id),
                "title": record.title,
                "agency": record.agency,
                "region": record.region,
                "effective_date": (
                    record.effective_date.isoformat()
                    if record.effective_date is not None
                    else None
                ),
                "expiry_date": (
                    record.expiry_date.isoformat()
                    if record.expiry_date is not None
                    else None
                ),
                "version": record.version,
                "article_no": record.article_no,
                "source": record.source,
                "content": content,
                "content_hash": record.content_hash,
            },
        }

    def _document_chunk(
        self,
        identity: UserIdentity,
        session_id: UUID,
        document: Document,
        chunk: dict,
    ) -> dict:
        redacted_text = chunk["redacted_text"]
        from app.rag.provenance import content_sha256

        dense = self.encoder.encode_dense([redacted_text])[0]
        sparse = self.encoder.encode_sparse([redacted_text])[0]
        return {
            "id": chunk["id"],
            "dense": dense,
            "sparse": sparse,
            "payload": {
                "scope": "user_document",
                "tenant_id": str(identity.tenant_id),
                "user_id": str(identity.id),
                "session_id": str(session_id),
                "document_id": str(document.id),
                "page_index": chunk["page_index"],
                "content_hash": content_sha256(redacted_text),
                "redacted_text": redacted_text,
            },
        }
