from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.auth.router import router as auth_router
from app.config import Settings, get_settings
from app.db.session import create_database_engine, create_session_factory
from app.documents.router import router as documents_router
from app.orchestrator.celery_app import configure_celery
from app.orchestrator.router import router as orchestrator_router
from app.rag.router import router as rag_router
from app.sessions.router import router as sessions_router
from app.system import router as system_router


def _openapi_with_auth_contract(application: FastAPI) -> dict:
    if application.openapi_schema:
        return application.openapi_schema
    schema = get_openapi(
        title=application.title,
        version=application.version,
        routes=application.routes,
    )
    security_schemes = schema.get("components", {}).get("securitySchemes", {})
    if "AccessCookie" in security_schemes:
        security_schemes["AccessCookie"]["name"] = (
            application.state.settings.access_cookie_name
        )
    if "RefreshCookie" in security_schemes:
        security_schemes["RefreshCookie"]["name"] = (
            application.state.settings.refresh_cookie_name
        )
    if "CsrfCookie" in security_schemes:
        security_schemes["CsrfCookie"]["name"] = (
            application.state.settings.csrf_cookie_name
        )
    paths = schema["paths"]
    for path, methods in paths.items():
        for operation in methods.values():
            if not isinstance(operation, dict):
                continue
            operation.pop("security", None)
        if path == "/api/v1/auth/login":
            continue
        if path == "/api/v1/auth/refresh":
            methods["post"]["security"] = [
                {"RefreshCookie": [], "CsrfCookie": [], "CsrfHeader": []}
            ]
        elif path == "/api/v1/auth/logout":
            methods["post"]["security"] = [
                {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
            ]
        elif path == "/api/v1/auth/me" or path.endswith("/messages"):
            for operation in methods.values():
                if isinstance(operation, dict):
                    operation["security"] = [{"AccessCookie": []}]
        elif path == "/api/v1/sessions":
            methods["get"]["security"] = [{"AccessCookie": []}]
            methods["post"]["security"] = [
                {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
            ]
        elif path.startswith("/api/v1/sessions/"):
            for operation in methods.values():
                if isinstance(operation, dict):
                    operation["security"] = [
                        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
                    ]
        elif path == "/api/v1/documents" or path.startswith("/api/v1/documents/"):
            # Reads need only the access cookie; writes additionally require
            # the CSRF cookie + header (double-submit).
            for method, operation in methods.items():
                if not isinstance(operation, dict):
                    continue
                if method == "get":
                    operation["security"] = [{"AccessCookie": []}]
                else:
                    operation["security"] = [
                        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
                    ]
        elif path.startswith("/api/v1/admin/"):
            # Milestone 4 admin corpus routes: reads need the access cookie,
            # writes additionally require the CSRF cookie + header.
            for method, operation in methods.items():
                if not isinstance(operation, dict):
                    continue
                if method == "get":
                    operation["security"] = [{"AccessCookie": []}]
                else:
                    operation["security"] = [
                        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
                    ]
        elif path.startswith("/api/v1/runs"):
            # Milestone 5 orchestration routes: reads need the access cookie,
            # writes additionally require the CSRF cookie + header.
            for method, operation in methods.items():
                if not isinstance(operation, dict):
                    continue
                if method == "get":
                    operation["security"] = [{"AccessCookie": []}]
                else:
                    operation["security"] = [
                        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
                    ]
    application.openapi_schema = schema
    return schema


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_celery(settings)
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
    application.include_router(documents_router)
    application.include_router(rag_router)
    application.include_router(orchestrator_router)
    application.openapi = lambda: _openapi_with_auth_contract(application)  # type: ignore[method-assign]
    return application


app = create_app()
