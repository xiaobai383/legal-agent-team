"""Milestone 4 RAG endpoints.

All three routes require the admin flag; the session search is an
admin-only diagnostic endpoint that returns full provenance fields.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import Settings
from app.rag.dependencies import AdminCsrfIdentity, AdminIdentity
from app.rag.encoders import build_reranker, build_text_encoder
from app.rag.parsing import parse_corpus_text
from app.rag.schemas import (
    CorpusImportRequest,
    CorpusImportResponse,
    CorpusVersionListResponse,
    CorpusVersionResponse,
    SearchResultResponse,
    SessionSearchRequest,
    SessionSearchResponse,
)
from app.rag.service import RagService, SessionOwnershipError
from app.rag.vectorstore import QdrantVectorStore


router = APIRouter(prefix="/api/v1", tags=["rag"])


def get_rag_service(request: Request) -> RagService:
    factory = getattr(request.app.state, "session_factory", None)
    settings = getattr(request.app.state, "settings", None)
    if factory is None or not isinstance(settings, Settings):
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return RagService(
        factory,
        settings,
        vector_store=QdrantVectorStore(
            settings.qdrant_url,
            dim=settings.embedding_dim,
            corpus_collection=settings.qdrant_collection_corpus,
            documents_collection=settings.qdrant_collection_documents,
            search_limit=settings.rag_search_fetch,
        ),
        encoder=build_text_encoder(settings),
        reranker=build_reranker(settings),
    )


@router.post(
    "/admin/legal-corpus/import",
    response_model=CorpusImportResponse,
    status_code=201,
)
def import_legal_corpus(
    payload: CorpusImportRequest,
    identity: AdminCsrfIdentity,
    service: RagService = Depends(get_rag_service),
) -> CorpusImportResponse:
    """Parse one law text and index its articles into the legal corpus."""
    try:
        law = parse_corpus_text(payload.text, source=payload.source)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    count = service.import_corpus_text(
        identity,
        source=payload.source,
        text=payload.text,
        effective_date=payload.effective_date,
        expiry_date=payload.expiry_date,
    )
    return CorpusImportResponse(
        title=law.title,
        version=law.version,
        article_count=count,
    )


@router.get(
    "/admin/legal-corpus/versions",
    response_model=CorpusVersionListResponse,
)
def list_legal_corpus_versions(
    identity: AdminIdentity,
    service: RagService = Depends(get_rag_service),
) -> CorpusVersionListResponse:
    """List indexed law titles with their versions and validity dates."""
    rows = service.list_versions(identity)
    return CorpusVersionListResponse(
        items=[
            CorpusVersionResponse(
                title=row["title"],
                version=row["version"],
                effective_date=row["effective_date"],
                expiry_date=row["expiry_date"],
                article_count=row["article_count"],
            )
            for row in rows
        ]
    )


@router.post("/sessions/{session_id}/search", response_model=SessionSearchResponse)
def search_session(
    session_id: UUID,
    payload: SessionSearchRequest,
    identity: AdminCsrfIdentity,
    service: RagService = Depends(get_rag_service),
) -> SessionSearchResponse:
    """Diagnostic admin retrieval: corpus + this session's confirmed docs."""
    try:
        items = service.search(
            identity,
            session_id,
            payload.query,
            top_k=payload.top_k,
        )
    except SessionOwnershipError as exc:
        raise HTTPException(status_code=404, detail="Session not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return SessionSearchResponse(
        session_id=str(session_id),
        query=payload.query,
        items=[
            SearchResultResponse(
                chunk_id=item.chunk_id,
                source_type=item.source_type,
                source=item.source,
                page_or_article=item.page_or_article,
                relevance=item.relevance,
                content_hash=item.content_hash,
                verified=item.verification.valid,
                verification_reason=item.verification.reason,
                expired=item.expired,
            )
            for item in items
        ],
    )
