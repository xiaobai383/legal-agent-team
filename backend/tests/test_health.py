import asyncio
from importlib import util
from pathlib import Path

from httpx import ASGITransport, AsyncClient


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MAIN_MODULE = BACKEND_ROOT / "app" / "main.py"


def _load_create_app():
    assert MAIN_MODULE.exists(), "backend/app/main.py must exist"

    spec = util.spec_from_file_location("legal_assistant_main", MAIN_MODULE)
    assert spec is not None and spec.loader is not None
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert hasattr(module, "create_app"), "main module must expose create_app"
    return module.create_app


def _get(path: str):
    async def request():
        app = _load_create_app()()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    return asyncio.run(request())


def test_health_reports_service_version_and_dependency_state():
    response = _get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "legal-assistant-api",
        "version": "0.1.0",
        "dependencies": {"api": "ok"},
    }


def test_version_reports_environment_and_git_revision():
    response = _get("/api/v1/version")

    assert response.status_code == 200
    assert response.json() == {
        "service": "legal-assistant-api",
        "version": "0.1.0",
        "environment": "development",
        "git_sha": "unknown",
    }


def test_openapi_is_exposed_under_versioned_api_prefix():
    docs_response = _get("/api/v1/docs")
    schema_response = _get("/api/v1/openapi.json")

    assert docs_response.status_code == 200
    assert schema_response.status_code == 200
    assert schema_response.json()["info"] == {
        "title": "Legal Assistant API",
        "version": "0.1.0",
    }
