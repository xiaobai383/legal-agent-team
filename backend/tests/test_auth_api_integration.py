import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text

from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.main import create_app


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct-admin-password"

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL or not APP_DATABASE_URL,
    reason="Set the PostgreSQL test URLs to run authentication API tests.",
)


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


@pytest.fixture
def auth_settings():
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="integration-jwt-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"Auth Test {tenant_id}",
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="Test Administrator",
        cookie_secure=False,
    )
    bootstrap_admin(settings)
    try:
        yield settings
    finally:
        command.downgrade(config, "base")


async def _login(client: AsyncClient, password: str = ADMIN_PASSWORD):
    return await client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": password},
    )


def test_login_sets_hardened_cookies_and_me_uses_database_identity(auth_settings):
    async def scenario():
        app = create_app(auth_settings)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await _login(client)
            assert response.status_code == 200
            assert set(response.json()) == {"user"}
            assert response.json()["user"]["email"] == ADMIN_EMAIL

            cookies = response.headers.get_list("set-cookie")
            access = next(value for value in cookies if value.startswith("legal_access="))
            refresh = next(value for value in cookies if value.startswith("legal_refresh="))
            csrf = next(value for value in cookies if value.startswith("legal_csrf="))
            assert "HttpOnly" in access and "SameSite=lax" in access
            assert "HttpOnly" in refresh and "Path=/api/v1/auth" in refresh
            assert "HttpOnly" not in csrf and "SameSite=lax" in csrf

            me = await client.get("/api/v1/auth/me")
            assert me.status_code == 200
            assert me.json()["display_name"] == "Test Administrator"
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_configured_cookie_names_work_for_login_refresh_and_logout(auth_settings):
    async def scenario():
        settings = auth_settings.model_copy(
            update={
                "access_cookie_name": "custom_access",
                "refresh_cookie_name": "custom_refresh",
                "csrf_cookie_name": "custom_csrf",
            }
        )
        app = create_app(settings)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            login = await _login(client)
            assert login.status_code == 200
            assert client.cookies["custom_access"]
            assert client.cookies["custom_refresh"]
            csrf_token = client.cookies["custom_csrf"]
            client.cookies.set(
                "legal_access", "stale-access", domain="testserver.local", path="/"
            )
            client.cookies.set(
                "legal_refresh",
                "stale-refresh",
                domain="testserver.local",
                path="/api/v1/auth",
            )
            client.cookies.set(
                "legal_csrf", "stale-csrf", domain="testserver.local", path="/"
            )

            assert (await client.get("/api/v1/auth/me")).status_code == 200
            assert (
                await client.post(
                    "/api/v1/auth/refresh",
                    headers={"X-CSRF-Token": csrf_token},
                )
            ).status_code == 200

            csrf_token = client.cookies["custom_csrf"]
            assert (
                await client.post(
                    "/api/v1/auth/logout",
                    headers={"X-CSRF-Token": csrf_token},
                )
            ).status_code == 204
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_login_failures_are_uniform_rate_limited_and_redacted_in_audit(auth_settings):
    async def scenario():
        app = create_app(auth_settings)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            wrong_password = await _login(client, "wrong-password")
            unknown_user = await client.post(
                "/api/v1/auth/login",
                json={"email": "unknown@example.com", "password": "wrong-password"},
            )
            assert wrong_password.status_code == unknown_user.status_code == 401
            assert wrong_password.json() == unknown_user.json()

            for _ in range(auth_settings.login_max_failures - 1):
                response = await _login(client, "wrong-password")
                assert response.status_code == 401
            blocked = await _login(client)
            assert blocked.status_code == 429
        app.state.database_engine.dispose()

    asyncio.run(scenario())

    engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")
    with engine.connect() as connection:
        stored = "\n".join(
            connection.execute(
                text("SELECT event_type || ' ' || event_data::text FROM audit_events")
            ).scalars()
        )
        rate_rows = connection.scalar(text("SELECT count(*) FROM login_rate_limits"))
        anonymous_failures = connection.scalar(
            text(
                "SELECT count(*) FROM audit_events "
                "WHERE event_type = 'auth.login_failed' AND user_id IS NULL"
            )
        )
    engine.dispose()
    assert "auth.login_failed" in stored
    assert ADMIN_EMAIL not in stored
    assert ADMIN_PASSWORD not in stored
    assert rate_rows == 2
    assert anonymous_failures == 1


def test_refresh_rotates_tokens_and_reuse_revokes_the_family(auth_settings):
    async def scenario():
        app = create_app(auth_settings)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            login = await _login(client)
            old_refresh = client.cookies["legal_refresh"]
            old_csrf = client.cookies["legal_csrf"]

            refreshed = await client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": old_csrf},
            )
            assert refreshed.status_code == 200
            new_refresh = client.cookies["legal_refresh"]
            new_csrf = client.cookies["legal_csrf"]
            assert new_refresh != old_refresh
            assert new_csrf != old_csrf

            reuse_headers = {
                "X-CSRF-Token": old_csrf,
                "Cookie": f"legal_refresh={old_refresh}; legal_csrf={old_csrf}",
            }
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://testserver",
            ) as reuse_client:
                reused = await reuse_client.post(
                    "/api/v1/auth/refresh", headers=reuse_headers
                )
            assert reused.status_code == 401

            revoked_family = await client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": new_csrf},
            )
            assert revoked_family.status_code == 401
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_refresh_survives_api_recreation_and_logout_requires_csrf(auth_settings):
    async def scenario():
        first_app = create_app(auth_settings)
        async with AsyncClient(
            transport=ASGITransport(app=first_app),
            base_url="http://testserver",
        ) as first_client:
            await _login(first_client)
            refresh_token = first_client.cookies["legal_refresh"]
            csrf_token = first_client.cookies["legal_csrf"]
            access_token = first_client.cookies["legal_access"]
        first_app.state.database_engine.dispose()

        second_app = create_app(auth_settings)
        async with AsyncClient(
            transport=ASGITransport(app=second_app),
            base_url="http://testserver",
        ) as second_client:
            second_client.cookies.set(
                "legal_access", access_token, domain="testserver.local", path="/"
            )
            second_client.cookies.set(
                "legal_refresh",
                refresh_token,
                domain="testserver.local",
                path="/api/v1/auth",
            )
            second_client.cookies.set(
                "legal_csrf", csrf_token, domain="testserver.local", path="/"
            )
            refreshed = await second_client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf_token},
            )
            assert refreshed.status_code == 200

            missing_csrf = await second_client.post("/api/v1/auth/logout")
            assert missing_csrf.status_code == 403
            csrf_token = second_client.cookies["legal_csrf"]
            logged_out = await second_client.post(
                "/api/v1/auth/logout",
                headers={"X-CSRF-Token": csrf_token},
            )
            assert logged_out.status_code == 204
            assert "legal_access" not in second_client.cookies
        second_app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_concurrent_failed_logins_update_one_atomic_rate_limit(auth_settings):
    async def scenario():
        app = create_app(auth_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            responses = await asyncio.gather(
                *[_login(client, "concurrent-wrong") for _ in range(20)]
            )
            statuses = [response.status_code for response in responses]
            assert statuses.count(401) == auth_settings.login_max_failures
            assert statuses.count(429) == 20 - auth_settings.login_max_failures
            blocked = await _login(client)
            assert blocked.status_code == 429
        app.state.database_engine.dispose()

    asyncio.run(scenario())

    engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT attempt_count, blocked_until FROM login_rate_limits")
        ).one()
    engine.dispose()
    assert row.attempt_count == auth_settings.login_max_failures + 1
    assert row.blocked_until is not None
