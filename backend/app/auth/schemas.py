"""Public authentication schemas; credentials never appear in responses."""

from uuid import UUID

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class UserResponse(BaseModel):
    id: UUID
    email: str
    display_name: str | None


class AuthResponse(BaseModel):
    user: UserResponse
