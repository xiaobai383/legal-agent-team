from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import get_settings


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    dependencies: dict[str, Literal["ok"]]


class VersionResponse(BaseModel):
    service: str
    version: str
    environment: str
    git_sha: str


router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.service_name,
        version=settings.app_version,
        dependencies={"api": "ok"},
    )


@router.get("/version", response_model=VersionResponse)
def version() -> VersionResponse:
    settings = get_settings()
    return VersionResponse(
        service=settings.service_name,
        version=settings.app_version,
        environment=settings.environment,
        git_sha=settings.git_sha,
    )
