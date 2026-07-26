import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.db.models import AuditEvent, Message, RefreshToken, Session, Tenant, User
from app.db.session import (
    create_database_engine,
    create_session_factory,
    database_transaction,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL to run PostgreSQL tests.",
)


def _alembic_config() -> Config:
    path = BACKEND_ROOT / "alembic.ini"
    assert path.is_file(), "backend/alembic.ini must exist"
    config = Config(str(path))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


@pytest.fixture
def migrated_database():
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_engine(MIGRATION_DATABASE_URL or "")
    try:
        yield engine
    finally:
        engine.dispose()
        command.downgrade(config, "base")


def test_migrations_upgrade_head_and_downgrade_base():
    config = _alembic_config()
    engine = create_engine(MIGRATION_DATABASE_URL or "")

    command.downgrade(config, "base")
    command.upgrade(config, "head")
    assert set(inspect(engine).get_table_names()) >= {
        "alembic_version",
        "tenants",
        "users",
        "sessions",
        "messages",
        "refresh_tokens",
        "audit_events",
    }

    command.downgrade(config, "base")
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM alembic_version")) == 0
    engine.dispose()


def test_runtime_role_is_non_owner_and_all_tenant_tables_force_rls(
    migrated_database,
):
    table_names = {
        "tenants",
        "users",
        "sessions",
        "messages",
        "refresh_tokens",
        "audit_events",
    }
    with migrated_database.connect() as connection:
        role = connection.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_roles WHERE rolname = 'legal_app'"
            )
        ).one()
        assert tuple(role) == (False, False, False, False)

        table_state = connection.execute(
            text(
                "SELECT c.relname, owner.rolname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c "
                "JOIN pg_roles owner ON owner.oid = c.relowner "
                "WHERE c.relkind = 'r' AND c.relname = ANY(:tables)"
            ),
            {"tables": sorted(table_names)},
        ).all()
        assert {row.relname for row in table_state} == table_names
        assert all(row.rolname != "legal_app" for row in table_state)
        assert all(row.relrowsecurity and row.relforcerowsecurity for row in table_state)

        policies = {
            row.tablename: f"{row.qual} {row.with_check}"
            for row in connection.execute(
                text(
                    "SELECT tablename, qual, with_check FROM pg_policies "
                    "WHERE schemaname = 'public' AND tablename = ANY(:tables)"
                ),
                {"tables": sorted(table_names)},
            )
        }
        assert set(policies) == table_names
        assert "app.tenant_id" in policies["tenants"]
        assert "app.tenant_id" in policies["users"]
        for table_name in (
            "sessions",
            "messages",
            "refresh_tokens",
            "audit_events",
        ):
            assert "app.tenant_id" in policies[table_name]
            assert "app.user_id" in policies[table_name]

        for table_name in table_names:
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert connection.scalar(
                    text(
                        "SELECT has_table_privilege("
                        "'legal_app', :table_name, :privilege)"
                    ),
                    {"table_name": table_name, "privilege": privilege},
                )

        message_columns = {
            column["name"] for column in inspect(connection).get_columns("messages")
        }
        assert "redacted_content" in message_columns
        assert "raw_content" not in message_columns
        assert "original_content" not in message_columns


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run RLS behavior tests.",
)
def test_sessions_and_messages_do_not_cross_tenant_or_user_boundaries(
    migrated_database,
):
    tenant_one, tenant_two = uuid4(), uuid4()
    user_one, user_two, user_three = uuid4(), uuid4(), uuid4()
    session_one, session_two, session_three = uuid4(), uuid4(), uuid4()
    message_one, message_two, message_three = uuid4(), uuid4(), uuid4()

    with migrated_database.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, :name)"),
            [
                {"id": tenant_one, "name": "Tenant One"},
                {"id": tenant_two, "name": "Tenant Two"},
            ],
        )
        connection.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :tenant_id, :email, :password_hash)"
            ),
            [
                {
                    "id": user_one,
                    "tenant_id": tenant_one,
                    "email": "one@example.test",
                    "password_hash": "test-hash-one",
                },
                {
                    "id": user_two,
                    "tenant_id": tenant_one,
                    "email": "two@example.test",
                    "password_hash": "test-hash-two",
                },
                {
                    "id": user_three,
                    "tenant_id": tenant_two,
                    "email": "three@example.test",
                    "password_hash": "test-hash-three",
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO sessions (id, tenant_id, user_id, title) "
                "VALUES (:id, :tenant_id, :user_id, :title)"
            ),
            [
                {
                    "id": session_one,
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "title": "Session One",
                },
                {
                    "id": session_two,
                    "tenant_id": tenant_one,
                    "user_id": user_two,
                    "title": "Session Two",
                },
                {
                    "id": session_three,
                    "tenant_id": tenant_two,
                    "user_id": user_three,
                    "title": "Session Three",
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO messages "
                "(id, tenant_id, user_id, session_id, role, sequence, redacted_content) "
                "VALUES (:id, :tenant_id, :user_id, :session_id, 'user', 1, :content)"
            ),
            [
                {
                    "id": message_one,
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "session_id": session_one,
                    "content": "redacted one",
                },
                {
                    "id": message_two,
                    "tenant_id": tenant_one,
                    "user_id": user_two,
                    "session_id": session_two,
                    "content": "redacted two",
                },
                {
                    "id": message_three,
                    "tenant_id": tenant_two,
                    "user_id": user_three,
                    "session_id": session_three,
                    "content": "redacted three",
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO refresh_tokens "
                "(tenant_id, user_id, token_hash, family_id, expires_at) "
                "VALUES (:tenant_id, :user_id, :token_hash, :family_id, "
                "now() + interval '1 day')"
            ),
            [
                {
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "token_hash": "token-hash-one",
                    "family_id": uuid4(),
                },
                {
                    "tenant_id": tenant_one,
                    "user_id": user_two,
                    "token_hash": "token-hash-two",
                    "family_id": uuid4(),
                },
                {
                    "tenant_id": tenant_two,
                    "user_id": user_three,
                    "token_hash": "token-hash-three",
                    "family_id": uuid4(),
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO audit_events (tenant_id, user_id, event_type) "
                "VALUES (:tenant_id, :user_id, :event_type)"
            ),
            [
                {
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "event_type": "test.one",
                },
                {
                    "tenant_id": tenant_one,
                    "user_id": user_two,
                    "event_type": "test.two",
                },
                {
                    "tenant_id": tenant_two,
                    "user_id": user_three,
                    "event_type": "test.three",
                },
            ],
        )

    app_engine = create_database_engine(APP_DATABASE_URL or "")
    session_factory = create_session_factory(app_engine)
    try:
        with database_transaction(session_factory, tenant_one, user_one) as session:
            assert set(session.scalars(select(Tenant.id))) == {tenant_one}
            assert set(session.scalars(select(User.id))) == {user_one, user_two}
            assert set(session.scalars(select(Session.id))) == {session_one}
            assert set(session.scalars(select(Message.id))) == {message_one}
            assert len(set(session.scalars(select(RefreshToken.id)))) == 1
            assert len(set(session.scalars(select(AuditEvent.id)))) == 1

        with database_transaction(session_factory, tenant_one, user_two) as session:
            assert set(session.scalars(select(Session.id))) == {session_two}
            assert set(session.scalars(select(Message.id))) == {message_two}

        with database_transaction(session_factory, tenant_two, user_three) as session:
            assert set(session.scalars(select(Session.id))) == {session_three}
            assert set(session.scalars(select(Message.id))) == {message_three}
    finally:
        app_engine.dispose()


def test_duplicate_constraints_and_tenant_cascade_are_enforced(migrated_database):
    tenant_id, user_id, session_id = uuid4(), uuid4(), uuid4()
    with migrated_database.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, 'Cascade Tenant')"),
            {"id": tenant_id},
        )
        connection.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :tenant_id, 'duplicate@example.test', 'test-hash')"
            ),
            {"id": user_id, "tenant_id": tenant_id},
        )
        connection.execute(
            text(
                "INSERT INTO sessions (id, tenant_id, user_id) "
                "VALUES (:id, :tenant_id, :user_id)"
            ),
            {"id": session_id, "tenant_id": tenant_id, "user_id": user_id},
        )
        connection.execute(
            text(
                "INSERT INTO messages "
                "(tenant_id, user_id, session_id, role, sequence, redacted_content) "
                "VALUES (:tenant_id, :user_id, :session_id, 'user', 1, 'redacted')"
            ),
            {"tenant_id": tenant_id, "user_id": user_id, "session_id": session_id},
        )
        connection.execute(
            text(
                "INSERT INTO refresh_tokens "
                "(tenant_id, user_id, token_hash, family_id, expires_at) "
                "VALUES (:tenant_id, :user_id, 'cascade-token-hash', :family_id, "
                "now() + interval '1 day')"
            ),
            {"tenant_id": tenant_id, "user_id": user_id, "family_id": uuid4()},
        )
        connection.execute(
            text(
                "INSERT INTO audit_events (tenant_id, user_id, event_type) "
                "VALUES (:tenant_id, :user_id, 'cascade.test')"
            ),
            {"tenant_id": tenant_id, "user_id": user_id},
        )

    with pytest.raises(IntegrityError):
        with migrated_database.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (tenant_id, email, password_hash) "
                    "VALUES (:tenant_id, 'duplicate@example.test', 'other-test-hash')"
                ),
                {"tenant_id": tenant_id},
            )

    with pytest.raises(IntegrityError):
        with migrated_database.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO messages "
                    "(tenant_id, user_id, session_id, role, sequence, redacted_content) "
                    "VALUES (:tenant_id, :user_id, :session_id, 'assistant', 1, 'redacted')"
                ),
                {
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "session_id": session_id,
                },
            )

    with migrated_database.begin() as connection:
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        for table_name in (
            "users",
            "sessions",
            "messages",
            "refresh_tokens",
            "audit_events",
        ):
            assert connection.scalar(
                text(f"SELECT count(*) FROM {table_name} WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            ) == 0


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run transaction behavior tests.",
)
def test_database_identity_settings_are_transaction_local(migrated_database):
    tenant_id, user_id = uuid4(), uuid4()
    app_engine = create_database_engine(APP_DATABASE_URL or "")
    session_factory = create_session_factory(app_engine)
    try:
        with database_transaction(session_factory, tenant_id, user_id) as session:
            assert session.scalar(text("SELECT current_setting('app.tenant_id', true)")) == str(
                tenant_id
            )
            assert session.scalar(text("SELECT current_setting('app.user_id', true)")) == str(
                user_id
            )

        with app_engine.connect() as connection:
            assert connection.scalar(
                text("SELECT current_setting('app.tenant_id', true)")
            ) in (None, "")
            assert connection.scalar(
                text("SELECT current_setting('app.user_id', true)")
            ) in (None, "")
    finally:
        app_engine.dispose()
