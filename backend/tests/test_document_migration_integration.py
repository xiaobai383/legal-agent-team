import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL to run PostgreSQL tests.",
)

_DOCUMENT_TABLES = {
    "documents",
    "document_pages",
    "document_placeholders",
    "document_redactions",
}


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


@pytest.fixture
def migrated_database():
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")
    try:
        yield engine
    finally:
        engine.dispose()
        command.downgrade(config, "base")


def test_document_tables_created_and_removed_by_migration():
    config = _alembic_config()
    engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")

    command.downgrade(config, "base")
    command.upgrade(config, "head")
    assert set(inspect(engine).get_table_names()) >= _DOCUMENT_TABLES

    command.downgrade(config, "0002_authentication_security")
    remaining = set(inspect(engine).get_table_names())
    assert _DOCUMENT_TABLES.isdisjoint(remaining)

    command.downgrade(config, "base")
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()


def test_migration_matches_sqlalchemy_model_metadata(migrated_database):
    command.check(_alembic_config())


def test_document_tables_force_rls_with_tenant_user_policies(migrated_database):
    with migrated_database.connect() as connection:
        table_state = connection.execute(
            text(
                "SELECT c.relname, owner.rolname, c.relrowsecurity, "
                "c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_roles owner ON owner.oid = c.relowner "
                "WHERE c.relkind = 'r' AND c.relname = ANY(:tables)"
            ),
            {"tables": sorted(_DOCUMENT_TABLES)},
        ).all()
        assert {row.relname for row in table_state} == _DOCUMENT_TABLES
        assert all(row.rolname == "legal_owner" for row in table_state)
        assert all(
            row.relrowsecurity and row.relforcerowsecurity for row in table_state
        )

        policies = {
            row.tablename: f"{row.qual} {row.with_check}"
            for row in connection.execute(
                text(
                    "SELECT tablename, qual, with_check FROM pg_policies "
                    "WHERE schemaname = 'public' AND tablename = ANY(:tables)"
                ),
                {"tables": sorted(_DOCUMENT_TABLES)},
            )
        }
        assert set(policies) == _DOCUMENT_TABLES
        for table_name in _DOCUMENT_TABLES:
            assert "app.tenant_id" in policies[table_name]
            assert "app.user_id" in policies[table_name]


def test_runtime_role_has_least_privilege_on_document_tables(migrated_database):
    with migrated_database.connect() as connection:
        for table_name in _DOCUMENT_TABLES:
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert connection.scalar(
                    text(
                        "SELECT has_table_privilege("
                        "'legal_app', :table_name, :privilege)"
                    ),
                    {"table_name": table_name, "privilege": privilege},
                ) is True


def test_document_tables_never_store_plaintext_content_columns(migrated_database):
    inspector = inspect(migrated_database)
    document_columns = {column["name"] for column in inspector.get_columns("documents")}
    assert "wrapped_dek" in document_columns
    assert "original_object_key" in document_columns
    # The document record itself must not hold plaintext bytes or a bare key.
    assert "content" not in document_columns
    assert "plaintext" not in document_columns
    assert "dek" not in document_columns

    placeholder_columns = {
        column["name"] for column in inspector.get_columns("document_placeholders")
    }
    assert "encrypted_value" in placeholder_columns
    assert "value" not in placeholder_columns

    redaction_columns = {
        column["name"] for column in inspector.get_columns("document_redactions")
    }
    # Positions and tokens only — never the raw detected value.
    assert "value" not in redaction_columns
    assert {"start_offset", "end_offset", "token"} <= redaction_columns


def test_deleting_document_cascades_to_all_child_rows(migrated_database):
    tenant_id = uuid4()
    user_id = uuid4()
    document_id = uuid4()
    with migrated_database.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, :name)"),
            {"id": tenant_id, "name": f"Doc Cascade {tenant_id}"},
        )
        connection.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :tenant_id, :email, 'hash')"
            ),
            {"id": user_id, "tenant_id": tenant_id, "email": "owner@example.test"},
        )
        connection.execute(
            text(
                "INSERT INTO documents "
                "(id, tenant_id, user_id, filename, content_type, byte_size, "
                "status, wrapped_dek, original_object_key) "
                "VALUES (:id, :tenant_id, :user_id, 'contract.pdf', "
                "'application/pdf', 100, 'confirmed', :dek, :key)"
            ),
            {
                "id": document_id,
                "tenant_id": tenant_id,
                "user_id": user_id,
                "dek": b"wrapped-dek-bytes",
                "key": f"{tenant_id}/{document_id}/original",
            },
        )
        connection.execute(
            text(
                "INSERT INTO document_pages "
                "(tenant_id, user_id, document_id, page_index, redacted_text) "
                "VALUES (:tenant_id, :user_id, :document_id, 0, 'redacted 【身份证_1】')"
            ),
            {"tenant_id": tenant_id, "user_id": user_id, "document_id": document_id},
        )
        connection.execute(
            text(
                "INSERT INTO document_placeholders "
                "(tenant_id, user_id, document_id, token, category, "
                "encrypted_value, occurrence_count) "
                "VALUES (:tenant_id, :user_id, :document_id, '【身份证_1】', "
                "'resident_id', :value, 1)"
            ),
            {
                "tenant_id": tenant_id,
                "user_id": user_id,
                "document_id": document_id,
                "value": b"encrypted-id-value",
            },
        )
        connection.execute(
            text(
                "INSERT INTO document_redactions "
                "(tenant_id, user_id, document_id, page_index, category, token, "
                "start_offset, end_offset) "
                "VALUES (:tenant_id, :user_id, :document_id, 0, 'resident_id', "
                "'【身份证_1】', 8, 26)"
            ),
            {"tenant_id": tenant_id, "user_id": user_id, "document_id": document_id},
        )

    with migrated_database.begin() as connection:
        connection.execute(
            text("DELETE FROM documents WHERE id = :id"), {"id": document_id}
        )

    with migrated_database.connect() as connection:
        for table_name in ("document_pages", "document_placeholders", "document_redactions"):
            assert connection.scalar(
                text(f"SELECT count(*) FROM {table_name} WHERE document_id = :id"),
                {"id": document_id},
            ) == 0
