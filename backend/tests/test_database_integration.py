import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, delete, insert, inspect, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.auth.security import verify_password
from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.db.models import (
    AuditEvent,
    LoginRateLimit,
    Message,
    RefreshToken,
    Session,
    Tenant,
    User,
)
from app.db.session import (
    create_database_engine,
    create_session_factory,
    database_transaction,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL to run PostgreSQL tests.",
)


def _assert_insufficient_privilege(error: pytest.ExceptionInfo[DBAPIError]) -> None:
    assert getattr(error.value.orig, "sqlstate", None) == "42501"


@contextmanager
def _runtime_session_factory() -> Iterator:
    engine = create_database_engine(APP_DATABASE_URL or "")
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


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
    engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")
    try:
        yield engine
    finally:
        engine.dispose()
        command.downgrade(config, "base")


def test_migrations_upgrade_head_and_downgrade_base():
    config = _alembic_config()
    engine = create_engine(BOOTSTRAP_DATABASE_URL or MIGRATION_DATABASE_URL or "")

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
        assert connection.scalar(
            text(
                "SELECT count(*) FROM pg_namespace namespace "
                "JOIN LATERAL aclexplode(namespace.nspacl) acl ON true "
                "JOIN pg_roles grantee ON grantee.oid = acl.grantee "
                "WHERE namespace.nspname = 'public' "
                "AND grantee.rolname = 'legal_app'"
            )
        ) == 0
    engine.dispose()


def test_migration_matches_sqlalchemy_model_metadata(migrated_database):
    command.check(_alembic_config())


def test_auth_migration_adds_hashed_security_state_and_runtime_grants(
    migrated_database,
):
    inspector = inspect(migrated_database)
    refresh_columns = {
        column["name"]: column for column in inspector.get_columns("refresh_tokens")
    }

    assert "login_rate_limits" in inspector.get_table_names()
    assert refresh_columns["csrf_hash"]["nullable"] is False
    assert set(LoginRateLimit.__table__.columns.keys()) >= {
        "key_hash",
        "window_started_at",
        "attempt_count",
        "blocked_until",
    }
    with migrated_database.connect() as connection:
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert connection.scalar(
                text(
                    "SELECT has_table_privilege("
                    "'legal_app', 'login_rate_limits', :privilege)"
                ),
                {"privilege": privilege},
            ) is True


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run anonymous audit tests.",
)
def test_anonymous_login_failure_audit_policy_is_insert_only(migrated_database):
    tenant_id = uuid4()
    with migrated_database.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, :name)"),
            {"id": tenant_id, "name": f"Anonymous audit {tenant_id}"},
        )
        policies = connection.execute(
            text(
                "SELECT policyname, cmd, qual, with_check FROM pg_policies "
                "WHERE tablename = 'audit_events' ORDER BY policyname"
            )
        ).mappings().all()
    assert [policy["policyname"] for policy in policies] == [
        "audit_events_authenticated",
        "audit_events_login_failure",
    ]
    assert policies[1]["cmd"] == "INSERT"
    assert policies[1]["qual"] is None
    assert "auth.login_failed" in policies[1]["with_check"]

    with _runtime_session_factory() as session_factory:
        with database_transaction(session_factory, tenant_id) as session:
            tenant_setting, user_setting, predicate = session.execute(
                text(
                    "SELECT current_setting('app.tenant_id', true), "
                    "current_setting('app.user_id', true), "
                    "CAST(:tenant_id AS uuid) = NULLIF(current_setting('app.tenant_id', true), '')::uuid "
                    "AND NULLIF(current_setting('app.user_id', true), '')::uuid IS NULL"
                ),
                {"tenant_id": str(tenant_id)},
            ).one()
            assert (tenant_setting, user_setting, predicate) == (str(tenant_id), "", True)
            session.execute(
                text(
                    "INSERT INTO audit_events "
                    "(tenant_id, user_id, event_type, event_data) "
                    "VALUES (:tenant_id, NULL, 'auth.login_failed', "
                    "CAST(:event_data AS jsonb))"
                ),
                {"tenant_id": tenant_id, "event_data": '{"reason":"unknown_user"}'},
            )

    with _runtime_session_factory() as session_factory:
        with database_transaction(session_factory, tenant_id) as session:
            assert session.scalar(select(AuditEvent.id)) is None


def test_bootstrap_admin_is_idempotent_and_does_not_rotate_existing_password(
    migrated_database,
):
    tenant_id = uuid4()
    first = Settings(
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        bootstrap_tenant_name=f"Bootstrap {tenant_id}",
        bootstrap_admin_email=" ADMIN@Example.COM ",
        bootstrap_admin_password="first-bootstrap-password",
        bootstrap_admin_display_name="Initial Admin",
    )
    second = Settings(
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        bootstrap_tenant_name=f"Bootstrap {tenant_id}",
        bootstrap_admin_email="admin@example.com",
        bootstrap_admin_password="different-password",
        bootstrap_admin_display_name="Changed Name",
    )

    created = bootstrap_admin(first)
    reused = bootstrap_admin(second)

    assert created.tenant_created is True
    assert created.user_created is True
    assert reused == type(reused)(tenant_id, created.user_id, False, False)
    with migrated_database.connect() as connection:
        row = connection.execute(
            text(
                "SELECT email, password_hash, display_name FROM users WHERE id = :id"
            ),
            {"id": created.user_id},
        ).one()
    assert row.email == "admin@example.com"
    assert verify_password(row.password_hash, "first-bootstrap-password") is True
    assert verify_password(row.password_hash, "different-password") is False
    assert row.display_name == "Initial Admin"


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
        roles = connection.execute(
            text(
                "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_roles WHERE rolname IN ('legal_owner', 'legal_app')"
            )
        ).all()
        assert {
            role.rolname: tuple(role)[1:]
            for role in roles
        } == {
            "legal_owner": (False, False, False, False),
            "legal_app": (False, False, False, False),
        }
        assert connection.scalar(
            text(
                "SELECT owner.rolname FROM pg_database database "
                "JOIN pg_roles owner ON owner.oid = database.datdba "
                "WHERE database.datname = current_database()"
            )
        ) == "legal_owner"
        assert connection.scalar(
            text(
                "SELECT owner.rolname FROM pg_namespace namespace "
                "JOIN pg_roles owner ON owner.oid = namespace.nspowner "
                "WHERE namespace.nspname = 'public'"
            )
        ) == "legal_owner"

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
        assert all(row.rolname == "legal_owner" for row in table_state)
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
                has_privilege = connection.scalar(
                    text(
                        "SELECT has_table_privilege("
                        "'legal_app', :table_name, :privilege)"
                    ),
                    {"table_name": table_name, "privilege": privilege},
                )
                expected = not (
                    table_name == "audit_events"
                    and privilege in ("UPDATE", "DELETE")
                )
                assert has_privilege is expected

        message_columns = {
            column["name"] for column in inspect(connection).get_columns("messages")
        }
        assert "redacted_content" in message_columns
        assert "raw_content" not in message_columns
        assert "original_content" not in message_columns


def test_runtime_role_has_no_unused_sequence_privileges(migrated_database):
    with migrated_database.connect() as connection:
        assert connection.scalar(
            text(
                "SELECT count(*) FROM pg_default_acl defaults "
                "JOIN LATERAL aclexplode(defaults.defaclacl) acl ON true "
                "JOIN pg_roles grantee ON grantee.oid = acl.grantee "
                "WHERE defaults.defaclobjtype = 'S' AND grantee.rolname = 'legal_app'"
            )
        ) == 0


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
                "(tenant_id, user_id, token_hash, csrf_hash, family_id, expires_at) "
                "VALUES (:tenant_id, :user_id, :token_hash, :csrf_hash, :family_id, "
                "now() + interval '1 day')"
            ),
            [
                {
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "token_hash": "token-hash-one",
                    "csrf_hash": "1" * 64,
                    "family_id": uuid4(),
                },
                {
                    "tenant_id": tenant_one,
                    "user_id": user_two,
                    "token_hash": "token-hash-two",
                    "csrf_hash": "2" * 64,
                    "family_id": uuid4(),
                },
                {
                    "tenant_id": tenant_two,
                    "user_id": user_three,
                    "token_hash": "token-hash-three",
                    "csrf_hash": "3" * 64,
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
                "(tenant_id, user_id, token_hash, csrf_hash, family_id, expires_at) "
                "VALUES (:tenant_id, :user_id, 'cascade-token-hash', :csrf_hash, :family_id, "
                "now() + interval '1 day')"
            ),
            {
                "tenant_id": tenant_id,
                "user_id": user_id,
                "csrf_hash": "4" * 64,
                "family_id": uuid4(),
            },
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


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run summary integrity tests.",
)
def test_summary_pointer_only_accepts_messages_from_the_same_session(
    migrated_database,
):
    tenant_one, tenant_two = uuid4(), uuid4()
    user_one, user_two = uuid4(), uuid4()
    session_one, sibling_session, foreign_session = uuid4(), uuid4(), uuid4()
    own_message, sibling_message, foreign_message = uuid4(), uuid4(), uuid4()

    with migrated_database.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, :name)"),
            [
                {"id": tenant_one, "name": "Summary Tenant One"},
                {"id": tenant_two, "name": "Summary Tenant Two"},
            ],
        )
        connection.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :tenant_id, :email, 'test-hash')"
            ),
            [
                {
                    "id": user_one,
                    "tenant_id": tenant_one,
                    "email": "summary-one@example.test",
                },
                {
                    "id": user_two,
                    "tenant_id": tenant_two,
                    "email": "summary-two@example.test",
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO sessions (id, tenant_id, user_id) "
                "VALUES (:id, :tenant_id, :user_id)"
            ),
            [
                {"id": session_one, "tenant_id": tenant_one, "user_id": user_one},
                {"id": sibling_session, "tenant_id": tenant_one, "user_id": user_one},
                {"id": foreign_session, "tenant_id": tenant_two, "user_id": user_two},
            ],
        )
        connection.execute(
            text(
                "INSERT INTO messages "
                "(id, tenant_id, user_id, session_id, role, sequence, redacted_content) "
                "VALUES (:id, :tenant_id, :user_id, :session_id, 'assistant', 1, 'redacted')"
            ),
            [
                {
                    "id": own_message,
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "session_id": session_one,
                },
                {
                    "id": sibling_message,
                    "tenant_id": tenant_one,
                    "user_id": user_one,
                    "session_id": sibling_session,
                },
                {
                    "id": foreign_message,
                    "tenant_id": tenant_two,
                    "user_id": user_two,
                    "session_id": foreign_session,
                },
            ],
        )

    app_engine = create_database_engine(APP_DATABASE_URL or "")
    session_factory = create_session_factory(app_engine)
    try:
        for invalid_message_id in (sibling_message, foreign_message):
            with pytest.raises(IntegrityError):
                with database_transaction(session_factory, tenant_one, user_one) as session:
                    session.execute(
                        update(Session)
                        .where(Session.id == session_one)
                        .values(summary_through_message_id=invalid_message_id)
                    )

        with database_transaction(session_factory, tenant_one, user_one) as session:
            session.execute(
                update(Session)
                .where(Session.id == session_one)
                .values(summary_through_message_id=own_message)
            )
    finally:
        app_engine.dispose()

    with migrated_database.connect() as connection:
        assert connection.scalar(
            text(
                "SELECT summary_through_message_id FROM sessions WHERE id = :session_id"
            ),
            {"session_id": session_one},
        ) == own_message


@pytest.fixture
def rls_write_records(migrated_database):
    records = {
        "tenant_one": uuid4(),
        "tenant_two": uuid4(),
        "user_one": uuid4(),
        "user_sibling": uuid4(),
        "user_two": uuid4(),
        "session_one": uuid4(),
        "session_update_target": uuid4(),
        "session_sibling": uuid4(),
        "session_two": uuid4(),
        "message_one": uuid4(),
        "message_sibling": uuid4(),
        "message_two": uuid4(),
        "refresh_one": uuid4(),
        "refresh_sibling": uuid4(),
        "refresh_two": uuid4(),
        "audit_one": uuid4(),
        "audit_sibling": uuid4(),
        "audit_two": uuid4(),
    }
    with migrated_database.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, :name)"),
            [
                {"id": records["tenant_one"], "name": "Write Tenant One"},
                {"id": records["tenant_two"], "name": "Write Tenant Two"},
            ],
        )
        connection.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :tenant_id, :email, 'test-hash')"
            ),
            [
                {
                    "id": records["user_one"],
                    "tenant_id": records["tenant_one"],
                    "email": "write-one@example.test",
                },
                {
                    "id": records["user_sibling"],
                    "tenant_id": records["tenant_one"],
                    "email": "write-sibling@example.test",
                },
                {
                    "id": records["user_two"],
                    "tenant_id": records["tenant_two"],
                    "email": "write-two@example.test",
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
                    "id": records["session_one"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_one"],
                    "title": "Write Session One",
                },
                {
                    "id": records["session_update_target"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_one"],
                    "title": "Write Update Target",
                },
                {
                    "id": records["session_sibling"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_sibling"],
                    "title": "Write Sibling Session",
                },
                {
                    "id": records["session_two"],
                    "tenant_id": records["tenant_two"],
                    "user_id": records["user_two"],
                    "title": "Write Session Two",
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
                    "id": records["message_one"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_one"],
                    "session_id": records["session_one"],
                    "content": "write redacted one",
                },
                {
                    "id": records["message_sibling"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_sibling"],
                    "session_id": records["session_sibling"],
                    "content": "write sibling redacted",
                },
                {
                    "id": records["message_two"],
                    "tenant_id": records["tenant_two"],
                    "user_id": records["user_two"],
                    "session_id": records["session_two"],
                    "content": "write redacted two",
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO refresh_tokens "
                "(id, tenant_id, user_id, token_hash, csrf_hash, family_id, expires_at) "
                "VALUES (:id, :tenant_id, :user_id, :token_hash, :csrf_hash, :family_id, "
                "now() + interval '1 day')"
            ),
            [
                {
                    "id": records["refresh_one"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_one"],
                    "token_hash": "write-token-one",
                    "csrf_hash": "5" * 64,
                    "family_id": uuid4(),
                },
                {
                    "id": records["refresh_sibling"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_sibling"],
                    "token_hash": "write-token-sibling",
                    "csrf_hash": "6" * 64,
                    "family_id": uuid4(),
                },
                {
                    "id": records["refresh_two"],
                    "tenant_id": records["tenant_two"],
                    "user_id": records["user_two"],
                    "token_hash": "write-token-two",
                    "csrf_hash": "7" * 64,
                    "family_id": uuid4(),
                },
            ],
        )
        connection.execute(
            text(
                "INSERT INTO audit_events (id, tenant_id, user_id, event_type) "
                "VALUES (:id, :tenant_id, :user_id, :event_type)"
            ),
            [
                {
                    "id": records["audit_one"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_one"],
                    "event_type": "write.one",
                },
                {
                    "id": records["audit_sibling"],
                    "tenant_id": records["tenant_one"],
                    "user_id": records["user_sibling"],
                    "event_type": "write.sibling",
                },
                {
                    "id": records["audit_two"],
                    "tenant_id": records["tenant_two"],
                    "user_id": records["user_two"],
                    "event_type": "write.two",
                },
            ],
        )
    return migrated_database, records


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run RLS write tests.",
)
def test_runtime_role_rejects_cross_identity_inserts(rls_write_records):
    _, records = rls_write_records
    cross_identity_inserts = (
        insert(Session).values(
            tenant_id=records["tenant_one"],
            user_id=records["user_sibling"],
            title="blocked sibling session",
        ),
        insert(Session).values(
            tenant_id=records["tenant_two"],
            user_id=records["user_two"],
            title="blocked session",
        ),
        insert(Message).values(
            tenant_id=records["tenant_one"],
            user_id=records["user_sibling"],
            session_id=records["session_sibling"],
            role="user",
            sequence=2,
            redacted_content="blocked sibling message",
        ),
        insert(Message).values(
            tenant_id=records["tenant_two"],
            user_id=records["user_two"],
            session_id=records["session_two"],
            role="user",
            sequence=2,
            redacted_content="blocked message",
        ),
        insert(RefreshToken).values(
            tenant_id=records["tenant_one"],
            user_id=records["user_sibling"],
            token_hash="blocked-sibling-token",
            csrf_hash="8" * 64,
            family_id=uuid4(),
            expires_at=text("now() + interval '1 day'"),
        ),
        insert(RefreshToken).values(
            tenant_id=records["tenant_two"],
            user_id=records["user_two"],
            token_hash="blocked-token",
            csrf_hash="9" * 64,
            family_id=uuid4(),
            expires_at=text("now() + interval '1 day'"),
        ),
        insert(AuditEvent).values(
            tenant_id=records["tenant_one"],
            user_id=records["user_sibling"],
            event_type="blocked.sibling.audit",
        ),
        insert(AuditEvent).values(
            tenant_id=records["tenant_two"],
            user_id=records["user_two"],
            event_type="blocked.audit",
        ),
    )
    with _runtime_session_factory() as session_factory:
        for statement in cross_identity_inserts:
            with pytest.raises(DBAPIError) as error:
                with database_transaction(
                    session_factory,
                    records["tenant_one"],
                    records["user_one"],
                ) as session:
                    session.execute(statement)
            _assert_insufficient_privilege(error)


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run RLS write tests.",
)
def test_runtime_role_rejects_identity_changing_updates(rls_write_records):
    _, records = rls_write_records
    with _runtime_session_factory() as session_factory:
        with pytest.raises(DBAPIError) as session_error:
            with database_transaction(
                session_factory,
                records["tenant_one"],
                records["user_one"],
            ) as session:
                session.execute(
                    update(Session)
                    .where(Session.id == records["session_update_target"])
                    .values(
                        tenant_id=records["tenant_one"],
                        user_id=records["user_sibling"],
                    )
                )
        _assert_insufficient_privilege(session_error)

        with pytest.raises(DBAPIError) as message_error:
            with database_transaction(
                session_factory,
                records["tenant_one"],
                records["user_one"],
            ) as session:
                session.execute(
                    update(Message)
                    .where(Message.id == records["message_one"])
                    .values(
                        tenant_id=records["tenant_one"],
                        user_id=records["user_sibling"],
                        session_id=records["session_sibling"],
                    )
                )
        _assert_insufficient_privilege(message_error)


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run RLS write tests.",
)
def test_runtime_role_cannot_update_or_delete_foreign_rows(rls_write_records):
    owner_engine, records = rls_write_records
    with _runtime_session_factory() as session_factory:
        with database_transaction(
            session_factory,
            records["tenant_one"],
            records["user_one"],
        ) as session:
            assert session.execute(
                update(Session)
                .where(Session.id == records["session_sibling"])
                .values(title="blocked update")
            ).rowcount == 0
            assert session.execute(
                update(Message)
                .where(Message.id == records["message_sibling"])
                .values(redacted_content="blocked update")
            ).rowcount == 0
            assert session.execute(
                delete(RefreshToken).where(
                    RefreshToken.id == records["refresh_sibling"]
                )
            ).rowcount == 0
            assert session.execute(
                delete(Message).where(Message.id == records["message_sibling"])
            ).rowcount == 0
            assert session.execute(
                delete(Session).where(Session.id == records["session_sibling"])
            ).rowcount == 0

    with owner_engine.connect() as connection:
        assert connection.scalar(
            text("SELECT title FROM sessions WHERE id = :id"),
            {"id": records["session_sibling"]},
        ) == "Write Sibling Session"
        assert connection.scalar(
            text("SELECT redacted_content FROM messages WHERE id = :id"),
            {"id": records["message_sibling"]},
        ) == "write sibling redacted"
        assert connection.scalar(
            text("SELECT count(*) FROM refresh_tokens WHERE id = :id"),
            {"id": records["refresh_sibling"]},
        ) == 1
        assert connection.scalar(
            text("SELECT count(*) FROM audit_events WHERE id = :id"),
            {"id": records["audit_sibling"]},
        ) == 1


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run RLS write tests.",
)
def test_runtime_role_can_insert_update_and_delete_own_rows(rls_write_records):
    owner_engine, records = rls_write_records
    own_session = uuid4()
    own_message = uuid4()
    own_refresh = uuid4()
    own_audit = uuid4()

    with _runtime_session_factory() as session_factory:
        with database_transaction(
            session_factory,
            records["tenant_one"],
            records["user_one"],
        ) as session:
            assert session.scalar(
                insert(Session).values(
                    id=own_session,
                    tenant_id=records["tenant_one"],
                    user_id=records["user_one"],
                    title="Own insert",
                ).returning(Session.id)
            ) == own_session
            assert session.scalar(
                insert(Message).values(
                    id=own_message,
                    tenant_id=records["tenant_one"],
                    user_id=records["user_one"],
                    session_id=own_session,
                    role="user",
                    sequence=1,
                    redacted_content="own insert",
                ).returning(Message.id)
            ) == own_message
            assert session.scalar(
                insert(RefreshToken).values(
                    id=own_refresh,
                    tenant_id=records["tenant_one"],
                    user_id=records["user_one"],
                    token_hash=f"own-{own_refresh.hex}",
                    csrf_hash="a" * 64,
                    family_id=uuid4(),
                    expires_at=text("now() + interval '1 day'"),
                ).returning(RefreshToken.id)
            ) == own_refresh
            assert session.scalar(
                insert(AuditEvent).values(
                    id=own_audit,
                    tenant_id=records["tenant_one"],
                    user_id=records["user_one"],
                    event_type="own.insert",
                ).returning(AuditEvent.id)
            ) == own_audit

            assert session.scalar(
                select(AuditEvent.event_type).where(AuditEvent.id == own_audit)
            ) == "own.insert"
            assert session.execute(
                update(Session)
                .where(Session.id == own_session)
                .values(title="Own update")
            ).rowcount == 1
            assert session.execute(
                update(Message)
                .where(Message.id == own_message)
                .values(redacted_content="own update")
            ).rowcount == 1
            assert session.execute(
                update(RefreshToken)
                .where(RefreshToken.id == own_refresh)
                .values(revoked_at=text("now()"))
            ).rowcount == 1
            assert session.execute(
                delete(Message).where(Message.id == own_message)
            ).rowcount == 1
            assert session.execute(
                delete(RefreshToken).where(RefreshToken.id == own_refresh)
            ).rowcount == 1
            assert session.execute(
                delete(Session).where(Session.id == own_session)
            ).rowcount == 1

    with owner_engine.connect() as connection:
        assert connection.scalar(
            text("SELECT count(*) FROM sessions WHERE id = :id"), {"id": own_session}
        ) == 0
        assert connection.scalar(
            text("SELECT count(*) FROM messages WHERE id = :id"), {"id": own_message}
        ) == 0
        assert connection.scalar(
            text("SELECT count(*) FROM refresh_tokens WHERE id = :id"),
            {"id": own_refresh},
        ) == 0
        assert connection.scalar(
            text("SELECT event_type FROM audit_events WHERE id = :id"),
            {"id": own_audit},
        ) == "own.insert"


@pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="Set LEGAL_ASSISTANT_TEST_DATABASE_URL to run audit privilege tests.",
)
def test_runtime_role_cannot_update_or_delete_audit_events(rls_write_records):
    _, records = rls_write_records
    statements = (
        update(AuditEvent)
        .where(AuditEvent.id == records["audit_one"])
        .values(event_type="blocked.update"),
        delete(AuditEvent).where(AuditEvent.id == records["audit_one"]),
    )
    with _runtime_session_factory() as session_factory:
        for statement in statements:
            with pytest.raises(DBAPIError) as error:
                with database_transaction(
                    session_factory,
                    records["tenant_one"],
                    records["user_one"],
                ) as session:
                    session.execute(statement)
            _assert_insufficient_privilege(error)
