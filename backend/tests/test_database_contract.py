from pathlib import Path
from inspect import signature
import tomllib
from uuid import UUID

from app.config import Settings
import yaml


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent


def _project_dependencies() -> tuple[list[str], list[str]]:
    project = tomllib.loads((BACKEND_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return project["project"]["dependencies"], project["project"][
        "optional-dependencies"
    ]["dev"]


def test_database_dependencies_are_locked_with_production_boundary():
    production, development = _project_dependencies()

    assert any(item.startswith("SQLAlchemy>=2.") for item in production)
    assert any(item.startswith("alembic>=1.") for item in production)
    assert any(item.startswith("psycopg[binary,pool]>=3.") for item in production)
    assert not any(item.startswith("agno") for item in production)
    assert any(item.startswith("agno") for item in development)

    production_lock = (BACKEND_ROOT / "requirements.lock").read_text(encoding="utf-8")
    development_lock = (BACKEND_ROOT / "requirements-dev.lock").read_text(
        encoding="utf-8"
    )

    assert "sqlalchemy==" in production_lock.lower()
    assert "alembic==" in production_lock.lower()
    assert "psycopg==" in production_lock.lower()
    assert "psycopg-pool==" in production_lock.lower()
    assert "--hash=sha256:" in production_lock
    assert "agno==" not in production_lock.lower()
    assert "agno==" in development_lock.lower()
    assert "--hash=sha256:" in development_lock


def test_database_module_boundaries_and_settings_exist():
    expected_modules = [
        BACKEND_ROOT / "app" / "db" / "__init__.py",
        BACKEND_ROOT / "app" / "db" / "base.py",
        BACKEND_ROOT / "app" / "db" / "models" / "__init__.py",
        BACKEND_ROOT / "app" / "db" / "models" / "identity.py",
        BACKEND_ROOT / "app" / "db" / "models" / "chat.py",
        BACKEND_ROOT / "app" / "db" / "models" / "documents.py",
        BACKEND_ROOT / "app" / "db" / "session.py",
    ]

    assert all(path.is_file() for path in expected_modules)

    settings = Settings(_env_file=None)
    assert settings.database_url is None
    assert settings.migration_database_url is None
    assert settings.default_tenant_id == UUID("00000000-0000-0000-0000-000000000001")


def test_model_metadata_declares_the_database_boundary():
    from app.db import models  # noqa: F401
    from app.db.base import Base

    assert set(Base.metadata.tables) == {
        "tenants",
        "users",
        "sessions",
        "messages",
        "refresh_tokens",
        "audit_events",
        "login_rate_limits",
        "documents",
        "document_pages",
        "document_placeholders",
        "document_redactions",
        # Milestone 4 (window A): versioned legal corpus
        "legal_corpus_records",
        # Milestone 5 (window B): blackboard orchestration (parallel window)
        "agent_tasks",
        "blackboard_entries",
        "reviews",
        "run_events",
        "runs",
        "stages",
    }


def test_models_encode_tenant_ownership_and_redacted_message_storage():
    from app.db import models  # noqa: F401
    from app.db.base import Base

    tables = Base.metadata.tables
    assert "tenant_id" in tables["users"].c
    for table_name in ("sessions", "messages", "refresh_tokens", "audit_events"):
        assert "tenant_id" in tables[table_name].c
        assert "user_id" in tables[table_name].c

    message_columns = {column.name for column in tables["messages"].c}
    assert "redacted_content" in message_columns
    assert "raw_content" not in message_columns
    assert "original_content" not in message_columns

    session_columns = tables["sessions"].c
    assert {"title", "summary", "summary_through_message_id", "updated_at"} <= {
        column.name for column in session_columns
    }

    for table in tables.values():
        for column in table.c:
            if column.name.endswith("_at"):
                assert column.type.timezone is True

    assert any(
        {column.name for column in constraint.columns} == {"tenant_id", "email"}
        for constraint in tables["users"].constraints
        if hasattr(constraint, "columns")
    )
    assert any(
        {column.name for column in constraint.columns} == {"session_id", "sequence"}
        for constraint in tables["messages"].constraints
        if hasattr(constraint, "columns")
    )
    assert any(
        {column.name for column in constraint.columns} == {"token_hash"}
        for constraint in tables["refresh_tokens"].constraints
        if hasattr(constraint, "columns")
    )


def test_model_constraint_names_are_unique_within_each_table():
    from app.db import models  # noqa: F401
    from app.db.base import Base

    for table in Base.metadata.tables.values():
        names = [constraint.name for constraint in table.constraints]
        assert None not in names
        assert len(names) == len(set(names)), f"duplicate constraint name on {table.name}"


def test_transaction_api_requires_explicit_tenant_and_optional_user_identity():
    from app.db.session import (
        create_database_engine,
        create_session_factory,
        database_transaction,
    )

    assert list(signature(create_database_engine).parameters)[:1] == ["database_url"]
    assert list(signature(create_session_factory).parameters) == ["engine"]
    parameters = signature(database_transaction).parameters
    assert list(parameters) == ["session_factory", "tenant_id", "user_id"]
    assert parameters["user_id"].default is None


def test_compose_separates_migration_owner_from_runtime_role():
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]

    database = services["db"]
    assert database["image"].startswith("postgres:16-alpine@sha256:")
    assert database["environment"]["POSTGRES_USER"] == "postgres"
    assert "BOOTSTRAP_PASSWORD" in database["environment"]["POSTGRES_PASSWORD"]
    assert any(
        str(volume).startswith("legal_assistant_postgres_data:")
        for volume in database["volumes"]
    )
    assert not any("docker-entrypoint-initdb.d" in str(volume) for volume in database["volumes"])
    assert "pg_isready" in " ".join(database["healthcheck"]["test"])

    coordinator = services["roles"]
    migration = services["migrate"]
    bootstrap = services["bootstrap"]
    api = services["api"]
    assert migration["image"] == bootstrap["image"] == api["image"]
    assert coordinator["depends_on"]["db"]["condition"] == "service_healthy"
    assert coordinator["restart"] == "no"
    assert "LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD" in coordinator["environment"]
    assert "LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD" in coordinator["environment"]
    assert "LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD" in coordinator["environment"]
    assert "legal_owner" in migration["environment"][
        "LEGAL_ASSISTANT_MIGRATION_DATABASE_URL"
    ]
    assert "legal_app" in api["environment"]["LEGAL_ASSISTANT_DATABASE_URL"]
    assert migration["depends_on"]["roles"]["condition"] == "service_completed_successfully"
    assert bootstrap["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert "legal_owner" in bootstrap["environment"][
        "LEGAL_ASSISTANT_MIGRATION_DATABASE_URL"
    ]
    assert api["depends_on"]["bootstrap"]["condition"] == "service_completed_successfully"
    api_environment = " ".join(str(value) for value in api["environment"].values())
    assert "BOOTSTRAP_PASSWORD" not in api_environment
    assert "OWNER_PASSWORD" not in api_environment

    assert "legal_assistant_postgres_data" in compose["volumes"]
    coordinator_script = PROJECT_ROOT / "infra" / "postgres" / "sync-roles.sh"
    assert coordinator_script.is_file()
    coordinator_source = coordinator_script.read_text(encoding="utf-8")
    for role in ("legal_owner", "legal_app"):
        assert role in coordinator_source
    assert coordinator_source.count("NOBYPASSRLS") >= 2
    assert coordinator_source.count("NOSUPERUSER") >= 2
    assert coordinator_source.count("NOCREATEROLE") >= 2

    dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY alembic.ini" in dockerfile
    assert "COPY migrations" in dockerfile


def test_backend_build_reuses_verified_downloads_across_network_retries():
    dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "--mount=type=cache,target=/root/.cache/pip" in dockerfile
    assert "--require-hashes" in dockerfile
    assert "--no-cache-dir" not in dockerfile


def test_postgresql_integration_test_runner_uses_disposable_real_database():
    test_compose_path = PROJECT_ROOT / "docker-compose.test.yml"
    runner_path = PROJECT_ROOT / "scripts" / "test-db.ps1"
    assert test_compose_path.is_file()
    assert runner_path.is_file()

    compose = yaml.safe_load(test_compose_path.read_text(encoding="utf-8"))
    database = compose["services"]["db-test"]
    assert database["image"].startswith("postgres:16-alpine@sha256:")
    assert database["environment"]["POSTGRES_USER"] == "postgres"
    assert database["tmpfs"] == ["/var/lib/postgresql/data"]
    assert any(str(port).startswith("127.0.0.1::5432") for port in database["ports"])
    assert not any("docker-entrypoint-initdb.d" in str(volume) for volume in database.get("volumes", []))
    coordinator = compose["services"]["roles-test"]
    assert coordinator["depends_on"]["db-test"]["condition"] == "service_healthy"

    runner = runner_path.read_text(encoding="utf-8")
    assert "LEGAL_ASSISTANT_TEST_POSTGRES_BOOTSTRAP_PASSWORD" in runner
    assert "LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL" in runner
    assert "LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL" in runner
    assert "LEGAL_ASSISTANT_TEST_DATABASE_URL" in runner
    assert "docker compose" in runner
    assert "--force-recreate" in runner
    assert "roles-test" in runner
    assert "down" in runner
    assert "--volumes" in runner

    check_script = (PROJECT_ROOT / "scripts" / "check.ps1").read_text(encoding="utf-8")
    assert "test-db.ps1" in check_script


def test_compose_smoke_uses_ephemeral_database_credentials_and_volume():
    smoke_script = (PROJECT_ROOT / "scripts" / "smoke.ps1").read_text(encoding="utf-8")

    assert "LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD" in smoke_script
    assert "LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD" in smoke_script
    assert "LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD" in smoke_script
    assert "[guid]::NewGuid()" in smoke_script
    assert "down --volumes" in smoke_script


def test_compose_smoke_exercises_cookie_auth_csrf_and_session_persistence():
    smoke_script = (PROJECT_ROOT / "scripts" / "smoke.ps1").read_text(encoding="utf-8")
    caddyfile = (PROJECT_ROOT / "infra" / "Caddyfile").read_text(encoding="utf-8")

    assert "LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_EMAIL" in smoke_script
    assert "@example.com" in smoke_script
    assert "WebRequestSession" in smoke_script
    assert "CookieContainer" in smoke_script
    for route in (
        "/api/v1/auth/login",
        "/api/v1/auth/me",
        "/api/v1/sessions",
        "/messages",
        "/api/v1/auth/logout",
    ):
        assert route in smoke_script
    assert "X-CSRF-Token" in smoke_script
    assert "restart api" in smoke_script
    assert "$accessToken" not in smoke_script
    assert "$refreshToken" not in smoke_script
    assert "$authCookies" not in smoke_script
    assert "$accessCookie" in smoke_script
    assert "$refreshCookie" in smoke_script
    assert "$runtimeLogs.Contains($accessCookie.Value)" in smoke_script
    assert "$runtimeLogs.Contains($refreshCookie.Value)" in smoke_script
    assert "$runtimeLogs.Contains($csrfValue)" in smoke_script
    assert "log {" not in caddyfile


def test_database_cleanup_scripts_preserve_primary_failures_and_report_cleanup_failures():
    for script_name in ("test-db.ps1", "smoke.ps1"):
        source = (PROJECT_ROOT / "scripts" / script_name).read_text(encoding="utf-8")
        assert "$primaryError" in source
        assert "$cleanupExitCode" in source
        assert "Write-Warning" in source
        assert "cleanup failed" in source.lower()


def test_migration_does_not_grant_unused_sequence_privileges():
    migration = (
        BACKEND_ROOT
        / "migrations"
        / "versions"
        / "0001_database_foundation.py"
    ).read_text(encoding="utf-8")

    assert "ALL SEQUENCES" not in migration
    assert "ALTER DEFAULT PRIVILEGES" not in migration
    assert "GRANT SELECT, INSERT ON TABLE audit_events TO legal_app" in migration
    assert "REVOKE ALL PRIVILEGES ON TABLE" in migration
    assert "REVOKE USAGE ON SCHEMA public FROM legal_app" in migration
