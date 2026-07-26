from fastapi import FastAPI

from app.auth.router import router as auth_router
from app.config import Settings, get_settings
from app.db.session import create_database_engine, create_session_factory
from app.sessions.router import router as sessions_router
from app.system import router as system_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    application = FastAPI(
        title="Legal Assistant API",
        version=settings.app_version,
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
        openapi_url="/api/v1/openapi.json",
    )
    application.state.settings = settings
    application.state.database_engine = None
    application.state.session_factory = None
    if settings.database_url:
        engine = create_database_engine(settings.database_url)
        application.state.database_engine = engine
        application.state.session_factory = create_session_factory(engine)
    application.include_router(system_router)
    application.include_router(auth_router)
    application.include_router(sessions_router)
    return application


app = create_app()
