"""Authenticated secure-document endpoints (upload → confirm → delete)."""

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
)

from app.auth.dependencies import require_csrf_identity, require_identity
from app.auth.service import UserIdentity
from app.documents.schemas import (
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentPageResponse,
    DocumentPlaceholderResponse,
    DocumentRedactionResponse,
    DocumentSummaryResponse,
    OriginalPageResponse,
    OriginalPreviewResponse,
)
from app.documents.service import (
    DocumentDetail,
    DocumentNotFoundError,
    DocumentService,
    DocumentSummary,
)


router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def get_document_service(request: Request) -> DocumentService:
    factory = getattr(request.app.state, "session_factory", None)
    settings = getattr(request.app.state, "settings", None)
    if factory is None or settings is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return DocumentService(factory, settings)


def _not_found(error: DocumentNotFoundError) -> None:
    raise HTTPException(status_code=404, detail="Document not found") from error


def _summary_response(value: DocumentSummary) -> DocumentSummaryResponse:
    return DocumentSummaryResponse(
        id=value.id,
        filename=value.filename,
        content_type=value.content_type,
        byte_size=value.byte_size,
        status=value.status,
        page_count=value.page_count,
        redaction_count=value.redaction_count,
        failure_reason=value.failure_reason,
        created_at=value.created_at,
        updated_at=value.updated_at,
        confirmed_at=value.confirmed_at,
    )


def _detail_response(value: DocumentDetail) -> DocumentDetailResponse:
    summary = _summary_response(value.summary)
    return DocumentDetailResponse(
        **summary.model_dump(),
        pages=[
            DocumentPageResponse(page_index=p.page_index, redacted_text=p.redacted_text)
            for p in value.pages
        ],
        placeholders=[
            DocumentPlaceholderResponse(
                token=item.token,
                category=item.category,
                occurrence_count=item.occurrence_count,
            )
            for item in value.placeholders
        ],
        redactions=[
            DocumentRedactionResponse(
                page_index=item.page_index,
                category=item.category,
                token=item.token,
                start_offset=item.start_offset,
                end_offset=item.end_offset,
            )
            for item in value.redactions
        ],
    )


@router.post("", response_model=DocumentSummaryResponse, status_code=201)
def upload_document(
    file: UploadFile = File(...),
    identity: UserIdentity = Depends(require_csrf_identity),
    service: DocumentService = Depends(get_document_service),
) -> DocumentSummaryResponse:
    data = file.file.read()
    try:
        summary = service.upload(
            identity,
            filename=file.filename or "upload",
            content_type=file.content_type,
            data=data,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _summary_response(summary)


@router.get("", response_model=DocumentListResponse)
def list_documents(
    identity: UserIdentity = Depends(require_identity),
    service: DocumentService = Depends(get_document_service),
) -> DocumentListResponse:
    return DocumentListResponse(
        items=[_summary_response(item) for item in service.list(identity)]
    )


@router.get("/{document_id}", response_model=DocumentDetailResponse)
def get_document(
    document_id: UUID,
    identity: UserIdentity = Depends(require_identity),
    service: DocumentService = Depends(get_document_service),
) -> DocumentDetailResponse:
    try:
        return _detail_response(service.get_detail(identity, document_id))
    except DocumentNotFoundError as exc:
        _not_found(exc)


@router.get("/{document_id}/original", response_model=OriginalPreviewResponse)
def preview_original(
    document_id: UUID,
    identity: UserIdentity = Depends(require_identity),
    service: DocumentService = Depends(get_document_service),
) -> OriginalPreviewResponse:
    try:
        pages = service.preview_original(identity, document_id)
    except DocumentNotFoundError as exc:
        _not_found(exc)
    return OriginalPreviewResponse(
        id=document_id,
        pages=[
            OriginalPageResponse(page_index=page.page_index, text=page.text)
            for page in pages
        ],
    )


@router.post("/{document_id}/confirm", response_model=DocumentSummaryResponse)
def confirm_document(
    document_id: UUID,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: DocumentService = Depends(get_document_service),
) -> DocumentSummaryResponse:
    try:
        return _summary_response(service.confirm(identity, document_id))
    except DocumentNotFoundError as exc:
        _not_found(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: DocumentService = Depends(get_document_service),
) -> Response:
    try:
        service.delete(identity, document_id)
    except DocumentNotFoundError as exc:
        _not_found(exc)
    return Response(status_code=204)
