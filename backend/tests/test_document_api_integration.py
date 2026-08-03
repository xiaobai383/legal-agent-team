"""End-to-end PostgreSQL integration tests for the secure document loop.

Exercises the real state machine over the running test database: upload →
synchronous parse/detect → ``awaiting_confirmation`` with detected spans, the
owner-only original-text preview, confirmation, tenant/user isolation, and
delete cascading both the stored (encrypted) object and the child rows. Only
redacted text and encrypted values are ever persisted.
"""

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text

from app.auth.security import hash_password
from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.main import create_app


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct-admin-password"

SAMPLE_ID = "440524188001010014"
SAMPLE_PHONE = "13800138000"
SAMPLE_TEXT = f"当事人身份证 {SAMPLE_ID}，联系电话 {SAMPLE_PHONE}。"

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL or not APP_DATABASE_URL,
    reason="Set the PostgreSQL test URLs to run document API tests.",
)


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


@pytest.fixture
def document_settings(tmp_path):
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="document-integration-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"Document Test {tenant_id}",
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="Test Administrator",
        cookie_secure=False,
        document_master_kek="document-integration-master-kek-value",
        document_storage_root=str(tmp_path / "documents"),
    )
    bootstrap_admin(settings)
    try:
        yield settings
    finally:
        command.downgrade(config, "base")


async def _login(client: AsyncClient, email: str, password: str):
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return response


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["legal_csrf"]}


async def _upload(
    client: AsyncClient,
    *,
    name: str = "case.txt",
    content: str = SAMPLE_TEXT,
    content_type: str = "text/plain",
    with_csrf: bool = True,
):
    headers = _csrf(client) if with_csrf else {}
    return await client.post(
        "/api/v1/documents",
        files={"file": (name, content.encode("utf-8"), content_type)},
        headers=headers,
    )


def _object_path(settings: Settings, document_id: str) -> Path:
    return (
        Path(settings.document_storage_root)
        / str(settings.default_tenant_id)
        / document_id
        / "original"
    )


def test_upload_detect_preview_confirm_loop(document_settings):
    async def scenario():
        app = create_app(document_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)

            denied = await _upload(client, with_csrf=False)
            assert denied.status_code == 403

            created = await _upload(client)
            assert created.status_code == 201
            body = created.json()
            document_id = body["id"]
            assert body["status"] == "awaiting_confirmation"
            assert body["page_count"] == 1
            assert body["redaction_count"] == 2
            assert body["failure_reason"] is None

            detail = await client.get(f"/api/v1/documents/{document_id}")
            assert detail.status_code == 200
            data = detail.json()
            page_text = data["pages"][0]["redacted_text"]
            assert SAMPLE_ID not in page_text
            assert SAMPLE_PHONE not in page_text
            assert "【身份证_1】" in page_text
            assert "【电话_1】" in page_text
            tokens = {item["token"] for item in data["placeholders"]}
            assert {"【身份证_1】", "【电话_1】"} <= tokens
            assert {item["category"] for item in data["redactions"]} == {
                "resident_id",
                "phone",
            }
            # No plaintext PII leaks through the detail payload.
            assert SAMPLE_ID not in detail.text
            assert SAMPLE_PHONE not in detail.text

            original = await client.get(f"/api/v1/documents/{document_id}/original")
            assert original.status_code == 200
            assert original.json()["pages"][0]["text"] == SAMPLE_TEXT

            # The stored original is encrypted at rest — no plaintext on disk.
            object_path = _object_path(document_settings, document_id)
            assert object_path.exists()
            stored = object_path.read_bytes()
            assert SAMPLE_ID.encode("utf-8") not in stored
            assert SAMPLE_TEXT.encode("utf-8") not in stored

            confirmed = await client.post(
                f"/api/v1/documents/{document_id}/confirm", headers=_csrf(client)
            )
            assert confirmed.status_code == 200
            assert confirmed.json()["status"] == "confirmed"
            assert confirmed.json()["confirmed_at"] is not None

            listed = await client.get("/api/v1/documents")
            assert [item["id"] for item in listed.json()["items"]] == [document_id]
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_other_user_cannot_access_document(document_settings):
    second_email = "second@example.com"
    second_password = "second-user-password"
    owner_engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")
    with owner_engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"),
            {"tenant": str(document_settings.default_tenant_id)},
        )
        connection.execute(text("SELECT set_config('app.user_id', '', true)"))
        connection.execute(
            text(
                "INSERT INTO users (tenant_id, email, password_hash, display_name) "
                "VALUES (:tenant_id, :email, :password_hash, 'Second User')"
            ),
            {
                "tenant_id": document_settings.default_tenant_id,
                "email": second_email,
                "password_hash": hash_password(second_password),
            },
        )
    owner_engine.dispose()

    async def scenario():
        app = create_app(document_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as owner:
            await _login(owner, ADMIN_EMAIL, ADMIN_PASSWORD)
            created = await _upload(owner)
            document_id = created.json()["id"]

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as intruder:
            await _login(intruder, second_email, second_password)
            assert (await intruder.get("/api/v1/documents")).json()["items"] == []
            detail = await intruder.get(f"/api/v1/documents/{document_id}")
            original = await intruder.get(
                f"/api/v1/documents/{document_id}/original"
            )
            confirm = await intruder.post(
                f"/api/v1/documents/{document_id}/confirm",
                headers=_csrf(intruder),
            )
            deleted = await intruder.delete(
                f"/api/v1/documents/{document_id}", headers=_csrf(intruder)
            )
            assert (
                detail.status_code
                == original.status_code
                == confirm.status_code
                == deleted.status_code
                == 404
            )
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_delete_cascades_stored_object_and_rows(document_settings):
    async def scenario():
        app = create_app(document_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            created = await _upload(client)
            document_id = created.json()["id"]

            object_path = _object_path(document_settings, document_id)
            assert object_path.exists()

            # Child rows exist before deletion.
            before = await client.get(f"/api/v1/documents/{document_id}")
            assert before.json()["pages"]
            assert before.json()["placeholders"]

            assert (
                await client.delete(f"/api/v1/documents/{document_id}")
            ).status_code == 403
            deleted = await client.delete(
                f"/api/v1/documents/{document_id}", headers=_csrf(client)
            )
            assert deleted.status_code == 204

            assert not object_path.exists()
            assert (
                await client.get(f"/api/v1/documents/{document_id}")
            ).status_code == 404
            assert (await client.get("/api/v1/documents")).json()["items"] == []
        app.state.database_engine.dispose()

    asyncio.run(scenario())
