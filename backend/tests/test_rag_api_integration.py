"""Milestone 4 integration tests: real PostgreSQL + real Qdrant.

Covers: migration 0004 upgrade/downgrade, admin-only corpus import/versions/
session search, provenance verification, expired-law downweighting, and
per-user isolation of identical uploaded files.
"""

import asyncio
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, text

from app.auth.service import UserIdentity
from app.auth.security import hash_password
from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.db.session import create_database_engine, create_session_factory
from app.documents.service import DocumentService
from app.main import create_app
from app.rag.vectorstore import QdrantVectorStore


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")
QDRANT_URL = os.environ.get("LEGAL_ASSISTANT_TEST_QDRANT_URL")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct-admin-password"

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL
    or not APP_DATABASE_URL
    or not QDRANT_URL,
    reason="Set the PostgreSQL test URLs and LEGAL_ASSISTANT_TEST_QDRANT_URL.",
)

LAW_TEXT = """# 中华人民共和国劳动法

1994年7月5日 第八届全国人民代表大会常务委员会第八次会议通过

2018年12月29日 第十三届全国人民代表大会常务委员会第七次会议《关于修改〈中华人民共和国劳动法〉等七部法律的决定》第二次修正

<!-- INFO END -->

## 第一章 总则

第一条 为了保护劳动者的合法权益，调整劳动关系，建立和维护适应社会主义市场经济的劳动制度，促进经济发展和社会进步，根据宪法，制定本法。

第二条 在中华人民共和国境内的企业、个体经济组织和与之形成劳动关系的劳动者，适用本法。
"""

EXPIRED_LAW_TEXT = """# 中华人民共和国失效示范法

2000年1月1日 第八届全国人民代表大会常务委员会第八次会议通过

<!-- INFO END -->

第一条 为了保护劳动者的合法权益，调整劳动关系，制定本法。
"""


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


@pytest.fixture
def rag_settings():
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="rag-integration-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"RAG Test {tenant_id}",
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="Test Administrator",
        cookie_secure=False,
        qdrant_url=QDRANT_URL or "http://localhost:6333",
        embedding_backend="deterministic",
    )
    bootstrap_admin(settings)
    try:
        yield settings
    finally:
        command.downgrade(config, "base")


@pytest.fixture
def clean_qdrant(rag_settings):
    store = QdrantVectorStore(
        rag_settings.qdrant_url,
        dim=rag_settings.embedding_dim,
        corpus_collection=rag_settings.qdrant_collection_corpus,
        documents_collection=rag_settings.qdrant_collection_documents,
    )
    store.delete_collection(rag_settings.qdrant_collection_corpus)
    store.delete_collection(rag_settings.qdrant_collection_documents)
    yield store


async def _login(client: AsyncClient, email: str, password: str):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return response


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["legal_csrf"]}


def _create_second_user(settings: Settings, email: str, password: str) -> UUID:
    owner_engine = create_engine(
        BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or ""
    )
    try:
        with owner_engine.begin() as connection:
            connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"),
                {"tenant": str(settings.default_tenant_id)},
            )
            connection.execute(text("SELECT set_config('app.user_id', '', true)"))
            user_id = connection.scalar(
                text(
                    "INSERT INTO users (tenant_id, email, password_hash, display_name) "
                    "VALUES (:tenant_id, :email, :password_hash, 'Second User') "
                    "RETURNING id"
                ),
                {
                    "tenant_id": settings.default_tenant_id,
                    "email": email,
                    "password_hash": hash_password(password),
                },
            )
        return UUID(str(user_id))
    finally:
        owner_engine.dispose()


def test_0004_migration_upgrades_and_downgrades(rag_settings):
    config = _alembic_config()
    engine = create_engine(
        BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or ""
    )
    try:
        command.downgrade(config, "0003_document_processing")
        with engine.connect() as connection:
            inspector = inspect(connection)
            assert "legal_corpus_records" not in inspector.get_table_names()
            assert "is_admin" not in {
                column["name"] for column in inspector.get_columns("users")
            }

        command.upgrade(config, "head")
        with engine.connect() as connection:
            inspector = inspect(connection)
            assert "legal_corpus_records" in inspector.get_table_names()
            assert "is_admin" in {
                column["name"] for column in inspector.get_columns("users")
            }
            row = connection.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname = 'legal_corpus_records'"
                )
            ).one()
            assert row == (True, True)

        command.downgrade(config, "0004_legal_corpus_rag")
        with engine.connect() as connection:
            inspector = inspect(connection)
            # 0004 is still applied: its table and column remain.
            assert "legal_corpus_records" in inspector.get_table_names()
            assert "is_admin" in {
                column["name"] for column in inspector.get_columns("users")
            }

        command.downgrade(config, "0003_document_processing")
        with engine.connect() as connection:
            inspector = inspect(connection)
            # Rolling 0004 back removes its table and column again.
            assert "legal_corpus_records" not in inspector.get_table_names()
            assert "is_admin" not in {
                column["name"] for column in inspector.get_columns("users")
            }
    finally:
        engine.dispose()
        command.upgrade(config, "head")


def test_bootstrap_admin_is_marked_admin(rag_settings):
    app_engine = create_database_engine(APP_DATABASE_URL or "")
    session_factory = create_session_factory(app_engine)
    try:
        from app.db.models import User
        from app.db.session import database_transaction

        with database_transaction(
            session_factory, rag_settings.default_tenant_id
        ) as session:
            admin = session.scalar(
                text("SELECT id FROM users WHERE email = :email"),
                {"email": ADMIN_EMAIL},
            )
            assert admin is not None
            user = session.get(User, UUID(str(admin)))
            assert user.is_admin is True
    finally:
        app_engine.dispose()


def test_admin_imports_corpus_lists_versions_and_searches(rag_settings, clean_qdrant):
    async def scenario():
        app = create_app(rag_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            imported = await client.post(
                "/api/v1/admin/legal-corpus/import",
                json={"source": "law.txt", "text": LAW_TEXT},
                headers=_csrf(client),
            )
            assert imported.status_code == 201
            body = imported.json()
            assert body["title"] == "中华人民共和国劳动法"
            assert body["article_count"] == 2

            versions = await client.get("/api/v1/admin/legal-corpus/versions")
            assert versions.status_code == 200
            assert versions.json()["items"][0]["title"] == "中华人民共和国劳动法"
            assert versions.json()["items"][0]["version"] == "2018-12-29"

            created = await client.post(
                "/api/v1/sessions",
                json={"title": "RAG session"},
                headers=_csrf(client),
            )
            session_id = created.json()["id"]
            searched = await client.post(
                f"/api/v1/sessions/{session_id}/search",
                json={"query": "保护劳动者的合法权益 劳动制度"},
                headers=_csrf(client),
            )
            assert searched.status_code == 200
            items = searched.json()["items"]
            assert items, "corpus search should return hits"
            first = items[0]
            assert first["source_type"] == "legal_corpus"
            assert first["source"] == "中华人民共和国劳动法（2018-12-29）"
            assert first["page_or_article"] in {"第一条", "第二条"}
            assert len(first["content_hash"]) == 64
            assert first["verified"] is True
            assert first["expired"] is False
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_non_admin_users_are_rejected_from_all_rag_endpoints(
    rag_settings, clean_qdrant
):
    second_user_id = _create_second_user(
        rag_settings, "second@example.com", "second-user-password"
    )
    del second_user_id

    async def scenario():
        app = create_app(rag_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, "second@example.com", "second-user-password")
            denied_import = await client.post(
                "/api/v1/admin/legal-corpus/import",
                json={"source": "law.txt", "text": LAW_TEXT},
                headers=_csrf(client),
            )
            denied_versions = await client.get("/api/v1/admin/legal-corpus/versions")
            session = await client.post(
                "/api/v1/sessions",
                json={"title": "Second session"},
                headers=_csrf(client),
            )
            denied_search = await client.post(
                f"/api/v1/sessions/{session.json()['id']}/search",
                json={"query": "劳动"},
                headers=_csrf(client),
            )
            assert denied_import.status_code == 403
            assert denied_versions.status_code == 403
            assert denied_search.status_code == 403
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_identical_files_from_two_users_stay_isolated(rag_settings, clean_qdrant):
    second_user_id = _create_second_user(
        rag_settings, "second@example.com", "second-user-password"
    )
    file_bytes = "【姓名】与【公司名称】签订劳动合同的纠纷材料全文。".encode("utf-8")

    async def scenario():
        app = create_app(rag_settings)
        owner_engine = create_engine(
            BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or ""
        )
        try:
            with owner_engine.begin() as connection:
                admin_user_id = connection.scalar(
                    text("SELECT id FROM users WHERE email = :email"),
                    {"email": ADMIN_EMAIL},
                )
        finally:
            owner_engine.dispose()
        identity = UserIdentity(
            id=UUID(str(admin_user_id)),
            tenant_id=rag_settings.default_tenant_id,
            email=ADMIN_EMAIL,
            display_name="Test Administrator",
        )
        second_identity = UserIdentity(
            id=second_user_id,
            tenant_id=rag_settings.default_tenant_id,
            email="second@example.com",
            display_name="Second User",
        )
        service = DocumentService(app.state.session_factory, rag_settings)
        admin_doc = service.upload(
            identity,
            filename="contract.txt",
            content_type="text/plain",
            data=file_bytes,
        )
        assert admin_doc.status == "awaiting_confirmation"
        service.confirm(identity, admin_doc.id)
        second_doc = service.upload(
            second_identity,
            filename="contract.txt",
            content_type="text/plain",
            data=file_bytes,
        )
        assert second_doc.status == "awaiting_confirmation"
        service.confirm(second_identity, second_doc.id)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            created = await client.post(
                "/api/v1/sessions",
                json={"title": "Isolation session"},
                headers=_csrf(client),
            )
            session_id = created.json()["id"]
            searched = await client.post(
                f"/api/v1/sessions/{session_id}/search",
                json={"query": "劳动合同 纠纷"},
                headers=_csrf(client),
            )
            assert searched.status_code == 200
            items = searched.json()["items"]
            document_chunks = [
                item
                for item in items
                if item["source_type"] == "user_document"
            ]
            assert document_chunks, "admin's confirmed document should be indexed"
            assert all(
                item["source"] == str(admin_doc.id)
                for item in document_chunks
            ), "chunks from the other user's identical file must not leak"
            assert all(item["verified"] is True for item in document_chunks)
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_search_marks_expired_laws_and_downweights_them(
    rag_settings, clean_qdrant
):
    async def scenario():
        app = create_app(rag_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            expired = await client.post(
                "/api/v1/admin/legal-corpus/import",
                json={
                    "source": "expired.txt",
                    "text": EXPIRED_LAW_TEXT,
                    "expiry_date": "2020-01-01",
                },
                headers=_csrf(client),
            )
            assert expired.status_code == 201
            active = await client.post(
                "/api/v1/admin/legal-corpus/import",
                json={"source": "law.txt", "text": LAW_TEXT},
                headers=_csrf(client),
            )
            assert active.status_code == 201
            created = await client.post(
                "/api/v1/sessions",
                json={"title": "Expiry session"},
                headers=_csrf(client),
            )
            session_id = created.json()["id"]
            searched = await client.post(
                f"/api/v1/sessions/{session_id}/search",
                json={"query": "保护劳动者的合法权益 调整劳动关系"},
                headers=_csrf(client),
            )
            assert searched.status_code == 200
            items = searched.json()["items"]
            corpus_items = [
                item for item in items if item["source_type"] == "legal_corpus"
            ]
            expired_items = [item for item in corpus_items if item["expired"]]
            active_items = [item for item in corpus_items if not item["expired"]]
            assert expired_items and active_items
            assert all(
                item["relevance"] <= min(
                    item2["relevance"] for item2 in active_items
                )
                for item in expired_items
            )
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_search_detects_tampered_content_hash(rag_settings, clean_qdrant):
    async def scenario():
        app = create_app(rag_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            imported = await client.post(
                "/api/v1/admin/legal-corpus/import",
                json={"source": "law.txt", "text": LAW_TEXT},
                headers=_csrf(client),
            )
            assert imported.status_code == 201
            # Tamper with the stored content hash of every corpus chunk: the
            # verifier must flag them instead of serving them blindly.
            store = QdrantVectorStore(
                rag_settings.qdrant_url,
                dim=rag_settings.embedding_dim,
                corpus_collection=rag_settings.qdrant_collection_corpus,
                documents_collection=rag_settings.qdrant_collection_documents,
            )
            hits = store.search_corpus(
                dense=[0.0] * rag_settings.embedding_dim,
                sparse={},
                limit=50,
            )
            assert hits
            tampered = []
            for hit in hits:
                payload = dict(hit.payload)
                payload["content_hash"] = "0" * 64
                tampered.append(
                    {
                        "id": hit.id,
                        "dense": [0.0] * rag_settings.embedding_dim,
                        "sparse": {},
                        "payload": payload,
                    }
                )
            store.upsert_corpus(tampered)

            created = await client.post(
                "/api/v1/sessions",
                json={"title": "Tamper session"},
                headers=_csrf(client),
            )
            session_id = created.json()["id"]
            searched = await client.post(
                f"/api/v1/sessions/{session_id}/search",
                json={"query": "保护劳动者的合法权益"},
                headers=_csrf(client),
            )
            assert searched.status_code == 200
            items = searched.json()["items"]
            assert items
            assert all(
                item["verified"] is False
                and "hash" in (item["verification_reason"] or "")
                for item in items
                if item["source_type"] == "legal_corpus"
            )
        app.state.database_engine.dispose()

    asyncio.run(scenario())


def test_openapi_documents_rag_endpoints_and_security(rag_settings):
    app = create_app(rag_settings)
    try:
        schema = app.openapi()
        paths = schema["paths"]
        assert "/api/v1/admin/legal-corpus/import" in paths
        assert "/api/v1/admin/legal-corpus/versions" in paths
        assert "/api/v1/sessions/{session_id}/search" in paths
        assert paths["/api/v1/admin/legal-corpus/versions"]["get"]["security"] == [
            {"AccessCookie": []}
        ]
        assert paths["/api/v1/admin/legal-corpus/import"]["post"]["security"] == [
            {
                "AccessCookie": [],
                "CsrfCookie": [],
                "CsrfHeader": [],
            }
        ]
        assert paths["/api/v1/sessions/{session_id}/search"]["post"]["security"] == [
            {
                "AccessCookie": [],
                "CsrfCookie": [],
                "CsrfHeader": [],
            }
        ]
    finally:
        app.state.database_engine.dispose()


def test_session_search_rejects_foreign_session(rag_settings, clean_qdrant):
    _create_second_user(rag_settings, "second@example.com", "second-user-password")

    async def scenario():
        app = create_app(rag_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as second_client:
            await _login(
                second_client, "second@example.com", "second-user-password"
            )
            created = await second_client.post(
                "/api/v1/sessions",
                json={"title": "Second user session"},
                headers=_csrf(second_client),
            )
            foreign_session_id = created.json()["id"]

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as admin_client:
            await _login(admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
            searched = await admin_client.post(
                f"/api/v1/sessions/{foreign_session_id}/search",
                json={"query": "劳动"},
                headers=_csrf(admin_client),
            )
            assert searched.status_code == 404
        app.state.database_engine.dispose()

    asyncio.run(scenario())
