"""Public schemas for conversation sessions and redacted messages."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class CreateSessionRequest(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=500)


class RenameSessionRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)


class SessionResponse(BaseModel):
    id: UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class SessionListResponse(BaseModel):
    items: list[SessionResponse]


class MessageResponse(BaseModel):
    id: UUID
    role: str
    sequence: int
    redacted_content: str
    created_at: datetime


class MessageListResponse(BaseModel):
    items: list[MessageResponse]
