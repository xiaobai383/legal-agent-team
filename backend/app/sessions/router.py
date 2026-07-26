"""Authenticated session and redacted-message endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.auth.dependencies import require_csrf_identity, require_identity
from app.auth.service import UserIdentity
from app.sessions.schemas import (
    CreateSessionRequest,
    MessageListResponse,
    MessageResponse,
    RenameSessionRequest,
    SessionListResponse,
    SessionResponse,
)
from app.sessions.service import SessionNotFoundError, SessionService


router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


def get_session_service(request: Request) -> SessionService:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return SessionService(factory)


def _session_response(value) -> SessionResponse:
    return SessionResponse(
        id=value.id,
        title=value.title,
        created_at=value.created_at,
        updated_at=value.updated_at,
    )


def _not_found(error: SessionNotFoundError) -> None:
    raise HTTPException(status_code=404, detail="Session not found") from error


@router.post("", response_model=SessionResponse, status_code=201)
def create_session(
    payload: CreateSessionRequest,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: SessionService = Depends(get_session_service),
) -> SessionResponse:
    try:
        return _session_response(service.create(identity, payload.title))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=SessionListResponse)
def list_sessions(
    identity: UserIdentity = Depends(require_identity),
    service: SessionService = Depends(get_session_service),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> SessionListResponse:
    return SessionListResponse(
        items=[
            _session_response(item)
            for item in service.list(identity, limit=limit, offset=offset)
        ]
    )


@router.patch("/{session_id}", response_model=SessionResponse)
def rename_session(
    session_id: UUID,
    payload: RenameSessionRequest,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: SessionService = Depends(get_session_service),
) -> SessionResponse:
    try:
        return _session_response(service.rename(identity, session_id, payload.title))
    except SessionNotFoundError as exc:
        _not_found(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/{session_id}", status_code=204)
def delete_session(
    session_id: UUID,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: SessionService = Depends(get_session_service),
) -> Response:
    try:
        service.delete(identity, session_id)
    except SessionNotFoundError as exc:
        _not_found(exc)
    return Response(status_code=204)


@router.get("/{session_id}/messages", response_model=MessageListResponse)
def list_messages(
    session_id: UUID,
    identity: UserIdentity = Depends(require_identity),
    service: SessionService = Depends(get_session_service),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> MessageListResponse:
    try:
        messages = service.list_messages(
            identity,
            session_id,
            limit=limit,
            offset=offset,
        )
    except SessionNotFoundError as exc:
        _not_found(exc)
    return MessageListResponse(
        items=[
            MessageResponse(
                id=message.id,
                role=message.role,
                sequence=message.sequence,
                redacted_content=message.redacted_content,
                created_at=message.created_at,
            )
            for message in messages
        ]
    )
