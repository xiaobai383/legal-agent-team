"""API schemas for the orchestration endpoints (milestone 5)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreateRunRequest(BaseModel):
    """Trigger a new orchestration run (test/demo entry, Feature Flag)."""

    session_id: UUID | None = Field(
        default=None, description="Optional owning session id"
    )
    request: dict = Field(description="Structured run request consumed by the planner")


class RunResponse(BaseModel):
    """Persisted run state as seen by its owner."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    stage_index: int
    session_id: UUID | None
    failure_reason: str | None
    result: dict | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class StageSummary(BaseModel):
    id: UUID
    stage_index: int
    name: str
    status: str
    created_at: datetime
    updated_at: datetime


class TaskSummary(BaseModel):
    id: UUID
    role: str
    status: str
    idempotency_key: str
    error: str | None
    created_at: datetime
    updated_at: datetime


class ReviewSummary(BaseModel):
    id: UUID
    stage_id: UUID
    judge: str
    verdict: str
    reason: str | None
    created_at: datetime


class RunDetailResponse(RunResponse):
    """Run details including its stages, tasks and reviews."""

    stages: list[StageSummary]
    tasks: list[TaskSummary]
    reviews: list[ReviewSummary]


class RunEventResponse(BaseModel):
    """One entry of the ordered per-run event stream."""

    model_config = ConfigDict(from_attributes=True)

    sequence: int
    event_type: str
    payload: dict
    created_at: datetime
