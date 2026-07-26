import asyncio
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text

from app.auth.security import hash_password
from app.auth.service import UserIdentity
from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.main import create_app
from app.sessions.service import SessionService


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct-admin-password"

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL or not APP_DATABASE_URL,
    reason="Set the PostgreSQL test URLs to run session API tests.",
)


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


@pytest.fixture
def session_settings():
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="session-integration-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"Session Test {tenant_id}",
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


async def _login(client: AsyncClient, email: str, password: str):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return response


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["legal_csrf"]}


def test_session_crud_requires_csrf_and_persists_across_api_recreation(
    session_settings,
):
    async def scenario():
        first_app = create_app(session_settings)
        async with AsyncClient(
            transport=ASGITransport(app=first_app),
            base_url="http://testserver",
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            denied = await client.post(
                "/api/v1/sessions", json={"title": "Matter one"}
            )
            assert denied.status_code == 403
            created = await client.post(
                "/api/v1/sessions",
                json={"title": "  Matter one  "},
                headers=_csrf(client),
            )
            assert created.status_code == 201
            session_id = created.json()["id"]
            assert created.json()["title"] == "Matter one"

            renamed = await client.patch(
                f"/api/v1/sessions/{session_id}",
                json={"title": "Renamed matter"},
                headers=_csrf(client),
            )
            assert renamed.status_code == 200
            assert renamed.json()["title"] == "Renamed matter"
            cookie_values = {
                "legal_access": client.cookies["legal_access"],
                "legal_csrf": client.cookies["legal_csrf"],
            }
        first_app.state.database_engine.dispose()

        second_app = create_app(session_settings)
        async with AsyncClient(
            transport=ASGITransport(app=second_app),
            base_url="http://testserver",
        ) as client:
            for name, value in cookie_values.items():
                client.cookies.set(name, value, domain="testserver.local", path="/")
            listed = await client.get("/api/v1/sessions")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()["items"]] == [session_id]

            deleted = await client.delete(
                f"/api/v1/sessions/{session_id}", headers=_csrf(client)
            )
            assert deleted.status_code == 204
            assert (await client.get("/api/v1/sessions")).json()["items"] == []
        second_app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_other_user_cannot_list_modify_delete_or_read_session(session_settings):
    second_email = "second@example.com"
    second_password = "second-user-password"
    owner_engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")
    with owner_engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"),
            {"tenant": str(session_settings.default_tenant_id)},
        )
        connection.execute(text("SELECT set_config('app.user_id', '', true)"))
        connection.execute(
            text(
                "INSERT INTO users (tenant_id, email, password_hash, display_name) "
                "VALUES (:tenant_id, :email, :password_hash, 'Second User')"
            ),
            {
                "tenant_id": session_settings.default_tenant_id,
                "email": second_email,
                "password_hash": hash_password(second_password),
            },
        )
    owner_engine.dispose()

    async def scenario():
        app = create_app(session_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as first_client:
            await _login(first_client, ADMIN_EMAIL, ADMIN_PASSWORD)
            created = await first_client.post(
                "/api/v1/sessions",
                json={"title": "Private matter"},
                headers=_csrf(first_client),
            )
            session_id = created.json()["id"]

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as second_client:
            await _login(second_client, second_email, second_password)
            assert (await second_client.get("/api/v1/sessions")).json()["items"] == []
            messages = await second_client.get(
                f"/api/v1/sessions/{session_id}/messages"
            )
            renamed = await second_client.patch(
                f"/api/v1/sessions/{session_id}",
                json={"title": "Stolen"},
                headers=_csrf(second_client),
            )
            deleted = await second_client.delete(
                f"/api/v1/sessions/{session_id}", headers=_csrf(second_client)
            )
            assert messages.status_code == renamed.status_code == deleted.status_code == 404
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_redacted_messages_and_six_turn_context_survive_restart(session_settings):
    async def scenario():
        app = create_app(session_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            user = login.json()["user"]
            created = await client.post(
                "/api/v1/sessions",
                json={"title": "Context matter"},
                headers=_csrf(client),
            )
            session_id = UUID(created.json()["id"])
            identity = UserIdentity(
                id=UUID(user["id"]),
                tenant_id=session_settings.default_tenant_id,
                email=user["email"],
                display_name=user["display_name"],
            )
            service = SessionService(app.state.session_factory)
            messages = [
                service.append_message(
                    identity,
                    session_id,
                    role="user" if index % 2 else "assistant",
                    redacted_content=f"redacted message {index}",
                )
                for index in range(1, 21)
            ]
            service.update_summary(
                identity,
                session_id,
                summary="Approved earlier summary",
                through_message_id=messages[3].id,
            )
            context = service.build_context(identity, session_id)
            assert context.summary == "Approved earlier summary"
            assert len(context.messages) == 12
            assert context.messages[0].redacted_content == "redacted message 9"
            access_token = client.cookies["legal_access"]
        app.state.database_engine.dispose()

        restarted = create_app(session_settings)
        async with AsyncClient(
            transport=ASGITransport(app=restarted),
            base_url="http://testserver",
        ) as client:
            client.cookies.set(
                "legal_access", access_token, domain="testserver.local", path="/"
            )
            response = await client.get(
                f"/api/v1/sessions/{session_id}/messages"
            )
            assert response.status_code == 200
            stored = response.json()["items"]
            assert len(stored) == 20
            assert all(set(item) >= {"redacted_content", "sequence"} for item in stored)
        restarted.state.database_engine.dispose()

    asyncio.run(scenario())


def test_concurrent_message_appends_allocate_unique_sequences(session_settings):
    async def scenario():
        app = create_app(session_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            login = await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            user = login.json()["user"]
            created = await client.post(
                "/api/v1/sessions",
                json={"title": "Concurrent matter"},
                headers=_csrf(client),
            )
            session_id = UUID(created.json()["id"])
            identity = UserIdentity(
                id=UUID(user["id"]),
                tenant_id=session_settings.default_tenant_id,
                email=user["email"],
                display_name=user["display_name"],
            )
            service = SessionService(app.state.session_factory)
            created_messages = await asyncio.gather(
                *[
                    asyncio.to_thread(
                        service.append_message,
                        identity,
                        session_id,
                        role="user",
                        redacted_content=f"concurrent {index}",
                    )
                    for index in range(8)
                ]
            )
            assert sorted(message.sequence for message in created_messages) == list(
                range(1, 9)
            )
        app.state.database_engine.dispose()

    asyncio.run(scenario())
