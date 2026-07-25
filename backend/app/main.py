from fastapi import FastAPI

from app.config import get_settings
from app.system import router as system_router


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title="Legal Assistant API",
        version=settings.app_version,
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
        openapi_url="/api/v1/openapi.json",
    )
    application.include_router(system_router)
    return application


app = create_app()
