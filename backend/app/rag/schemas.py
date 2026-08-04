"""Pydantic request/response models for milestone 4 RAG endpoints."""

from datetime import date

from pydantic import BaseModel, Field


class CorpusImportRequest(BaseModel):
    """One law text to parse and index as article-level corpus records."""

    source: str = Field(..., min_length=1, max_length=500)
    text: str = Field(..., min_length=1)
    effective_date: date | None = None
    expiry_date: date | None = None


class CorpusImportResponse(BaseModel):
    title: str
    version: str
    article_count: int


class CorpusVersionResponse(BaseModel):
    title: str
    version: str
    effective_date: date | None = None
    expiry_date: date | None = None
    article_count: int


class CorpusVersionListResponse(BaseModel):
    items: list[CorpusVersionResponse]


class SessionSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(8, ge=1, le=20)


class SearchResultResponse(BaseModel):
    chunk_id: str
    source_type: str
    source: str
    page_or_article: str
    relevance: float
    content_hash: str
    verified: bool
    verification_reason: str | None = None
    expired: bool


class SessionSearchResponse(BaseModel):
    session_id: str
    query: str
    items: list[SearchResultResponse]
