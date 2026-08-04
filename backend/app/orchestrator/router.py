"""Orchestration endpoints (milestone 5).

Public reads and cancellation follow the existing auth contract: reads use the
access cookie, writes additionally require the CSRF cookie + header. The run
trigger (``POST /api/v1/runs``) is a test/demo entry gated by the
``LEGAL_ASSISTANT_ORCHESTRATION_ENABLED`` Feature Flag (off by default).
"""

from __future__ import annotations

import asyncio
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.auth.dependencies import require_csrf_identity, require_identity
from app.auth.service import UserIdentity
from app.orchestrator.celery_app import dispatch_run
from app.orchestrator.schemas import (
    CreateRunRequest,
    ReviewSummary,
    RunDetailResponse,
    RunEventResponse,
    RunResponse,
    StageSummary,
    TaskSummary,
)
from app.orchestrator.service import (
    OrchestrationService,
    RunNotFoundError,
)
from app.orchestrator.state_machine import TERMINAL_RUN_STATUSES

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


def get_run_service(request: Request) -> OrchestrationService:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return OrchestrationService(factory)


def require_orchestration_enabled(request: Request) -> None:
    settings = getattr(request.app.state, "settings", None)
    if settings is None or not settings.orchestration_enabled:
        raise HTTPException(
            status_code=403,
            detail="Orchestration is disabled (Feature Flag)",
        )


def _run_response(run) -> RunResponse:
    return RunResponse(
        id=run.id,
        status=run.status,
        stage_index=run.stage_index,
        session_id=run.session_id,
        failure_reason=run.failure_reason,
        result=run.result,
        created_at=run.created_at,
        updated_at=run.updated_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def _not_found() -> None:
    raise HTTPException(status_code=404, detail="Run not found")


@router.post(
    "",
    response_model=RunResponse,
    status_code=201,
    summary="Trigger a new orchestration run (Feature Flag, off by default)",
)
def create_run(
    payload: CreateRunRequest,
    _flag: None = Depends(require_orchestration_enabled),
    identity: UserIdentity = Depends(require_csrf_identity),
    service: OrchestrationService = Depends(get_run_service),
) -> RunResponse:
    """Create a queued run and hand it to the worker via Celery."""
    try:
        run = service.create_run(
            identity,
            session_id=payload.session_id,
            request=payload.request,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dispatch_run(str(run.id), str(identity.tenant_id), str(identity.id))
    return _run_response(run)


@router.get(
    "/{run_id}",
    response_model=RunDetailResponse,
    summary="Get run details including stages, tasks and reviews",
)
def get_run(
    run_id: UUID,
    identity: UserIdentity = Depends(require_identity),
    service: OrchestrationService = Depends(get_run_service),
) -> RunDetailResponse:
    """Read one owned run with its persisted stages, tasks and reviews."""
    try:
        run = service.get_run(identity, run_id)
        stages = service.list_stages(identity, run_id)
        tasks = service.list_tasks(identity, run_id)
        reviews = service.get_reviews(identity, run_id)
    except RunNotFoundError:
        _not_found()
    return RunDetailResponse(
        **_run_response(run).model_dump(),
        stages=[
            StageSummary(
                id=stage.id,
                stage_index=stage.stage_index,
                name=stage.name,
                status=stage.status,
                created_at=stage.created_at,
                updated_at=stage.updated_at,
            )
            for stage in stages
        ],
        tasks=[
            TaskSummary(
                id=task.id,
                role=task.role,
                status=task.status,
                idempotency_key=task.idempotency_key,
                error=task.error,
                created_at=task.created_at,
                updated_at=task.updated_at,
            )
            for task in tasks
        ],
        reviews=[
            ReviewSummary(
                id=review.id,
                stage_id=review.stage_id,
                judge=review.judge,
                verdict=review.verdict,
                reason=review.reason,
                created_at=review.created_at,
            )
            for review in reviews
        ],
    )


@router.get(
    "/{run_id}/events",
    summary="SSE stream of run stage and task status events",
)
def stream_run_events(
    run_id: UUID,
    request: Request,
    identity: UserIdentity = Depends(require_identity),
    service: OrchestrationService = Depends(get_run_service),
    after: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    """Server-sent event stream (``text/event-stream``) that pushes stage and
    task status changes until the run reaches a terminal state."""
    try:
        service.get_run(identity, run_id)
    except RunNotFoundError:
        _not_found()

    async def generate():
        last_sequence = after
        while True:
            events = await run_in_threadpool(
                service.list_events,
                identity,
                run_id,
                after_sequence=last_sequence,
            )
            for event in events:
                last_sequence = event.sequence
                payload = json.dumps(event.payload, ensure_ascii=False)
                yield (
                    f"id: {event.sequence}\n"
                    f"event: {event.event_type}\n"
                    f"data: {payload}\n\n"
                )
            try:
                run = await run_in_threadpool(service.get_run, identity, run_id)
            except RunNotFoundError:
                break
            if run.status in TERMINAL_RUN_STATUSES:
                yield (
                    "event: run.terminal\n"
                    f"data: {json.dumps({'status': run.status})}\n\n"
                )
                break
            await asyncio.sleep(1)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/{run_id}/cancel",
    response_model=RunResponse,
    summary="Cancel a run that has not reached a terminal state",
)
def cancel_run(
    run_id: UUID,
    identity: UserIdentity = Depends(require_csrf_identity),
    service: OrchestrationService = Depends(get_run_service),
) -> RunResponse:
    """Cancel the run; queued tasks are marked cancelled and no further stage
    tasks are ever created."""
    try:
        run = service.cancel_run(identity, run_id)
    except RunNotFoundError:
        _not_found()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _run_response(run)
