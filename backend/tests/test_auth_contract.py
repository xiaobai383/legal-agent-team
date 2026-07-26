from pathlib import Path

from app.config import Settings
from app.db.models import LoginRateLimit, RefreshToken
from app.main import create_app


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = BACKEND_ROOT / "pyproject.toml"
PRODUCTION_LOCK = BACKEND_ROOT / "requirements.lock"
AUTH_MIGRATION = (
    BACKEND_ROOT / "migrations" / "versions" / "0002_authentication_security.py"
)
BOOTSTRAP_MODULE = BACKEND_ROOT / "app" / "bootstrap.py"
COMPOSE_FILE = BACKEND_ROOT.parent / "docker-compose.yml"


def test_auth_security_dependencies_are_production_locked():
    project = PYPROJECT.read_text(encoding="utf-8")
    lock = PRODUCTION_LOCK.read_text(encoding="utf-8")

    for dependency in ("argon2-cffi", "PyJWT", "email-validator"):
        assert dependency.lower() in project.lower()
        assert dependency.lower().replace("pyjwt", "pyjwt") in lock.lower()


def test_auth_models_store_only_hashed_secrets_and_rate_limit_keys():
    assert "csrf_hash" in RefreshToken.__table__.columns
    assert LoginRateLimit.__tablename__ == "login_rate_limits"
    assert set(LoginRateLimit.__table__.columns.keys()) >= {
        "key_hash",
        "window_started_at",
        "attempt_count",
        "blocked_until",
    }
    assert not {"email", "ip_address", "token", "csrf_token"}.intersection(
        LoginRateLimit.__table__.columns.keys()
    )


def test_auth_configuration_has_explicit_security_boundaries():
    settings = Settings()

    assert len(settings.jwt_secret.get_secret_value()) >= 32
    assert settings.access_token_minutes == 15
    assert settings.refresh_token_days == 7
    assert settings.login_max_failures == 5
    assert settings.login_window_minutes == 15
    assert settings.login_block_minutes == 15
    assert settings.access_cookie_name
    assert settings.refresh_cookie_name
    assert settings.csrf_cookie_name


def test_auth_migration_is_versioned_and_reversible():
    migration = AUTH_MIGRATION.read_text(encoding="utf-8")

    assert 'revision = "0002_authentication_security"' in migration
    assert 'down_revision = "0001_database_foundation"' in migration
    assert '"csrf_hash"' in migration
    assert '"login_rate_limits"' in migration
    assert "def downgrade()" in migration
    assert "REVOKE ALL PRIVILEGES ON TABLE login_rate_limits FROM legal_app" in migration


def test_bootstrap_runs_separately_from_runtime_api():
    bootstrap = BOOTSTRAP_MODULE.read_text(encoding="utf-8")
    compose = COMPOSE_FILE.read_text(encoding="utf-8")

    assert "def bootstrap_admin" in bootstrap
    assert "migration_database_url" in bootstrap
    assert "bootstrap:" in compose
    api_block = compose.split("  api:", 1)[1].split("  web:", 1)[0]
    assert "MIGRATION_DATABASE_URL" not in api_block
    assert "bootstrap:\n        condition: service_completed_successfully" in api_block


def test_auth_routes_are_exposed_without_bearer_token_responses():
    schema = create_app().openapi()

    assert set(schema["paths"]) >= {
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
    }
    login = schema["paths"]["/api/v1/auth/login"]["post"]
    response_schema = login["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert "token" not in str(response_schema).casefold()


def test_openapi_describes_cookie_authentication_and_csrf_as_one_required_boundary():
    schema = create_app().openapi()
    schemes = schema["components"]["securitySchemes"]

    assert schemes["AccessCookie"] == {
        "type": "apiKey",
        "in": "cookie",
        "name": "legal_access",
    }
    assert schemes["RefreshCookie"] == {
        "type": "apiKey",
        "in": "cookie",
        "name": "legal_refresh",
    }
    assert schemes["CsrfCookie"] == {
        "type": "apiKey",
        "in": "cookie",
        "name": "legal_csrf",
    }
    assert schemes["CsrfHeader"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-CSRF-Token",
    }

    assert "security" not in schema["paths"]["/api/v1/auth/login"]["post"]
    assert schema["paths"]["/api/v1/auth/me"]["get"]["security"] == [
        {"AccessCookie": []}
    ]
    assert schema["paths"]["/api/v1/auth/refresh"]["post"]["security"] == [
        {"RefreshCookie": [], "CsrfCookie": [], "CsrfHeader": []}
    ]
    assert schema["paths"]["/api/v1/auth/logout"]["post"]["security"] == [
        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
    ]
    assert schema["paths"]["/api/v1/sessions"]["post"]["security"] == [
        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
    ]


def test_openapi_uses_configured_cookie_names():
    schema = create_app(
        Settings(
            access_cookie_name="custom_access",
            refresh_cookie_name="custom_refresh",
            csrf_cookie_name="custom_csrf",
        )
    ).openapi()

    schemes = schema["components"]["securitySchemes"]
    assert schemes["AccessCookie"]["name"] == "custom_access"
    assert schemes["RefreshCookie"]["name"] == "custom_refresh"
    assert schemes["CsrfCookie"]["name"] == "custom_csrf"
