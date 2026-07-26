# Milestone 2: PostgreSQL Database Foundation

## Scope

This milestone adds only the multi-tenant database foundation. Authentication routes, session APIs, refresh-token issuance, and frontend login/session screens remain out of scope.

The new API uses:

- PostgreSQL 16 from a digest-pinned image;
- SQLAlchemy 2 models and transaction helpers;
- Alembic migrations through a database-owner connection;
- a fixed non-owner `legal_app` role for API traffic;
- transaction-local PostgreSQL settings for tenant and user identity;
- forced row-level security on every tenant-owned table.

Legacy code under `legal_agent_team/` and `legal_corpus/` is unchanged.

## Connection separation

`migrate` receives `LEGAL_ASSISTANT_MIGRATION_DATABASE_URL` and connects as `legal_owner`. The API receives only `LEGAL_ASSISTANT_DATABASE_URL` and connects as `legal_app`. The runtime role is granted table access but is neither a table owner nor a role with `BYPASSRLS`.

The following environment values must be supplied through an untracked `.env` or the process environment:

```text
LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD
LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD
```

Passwords embedded in Compose-generated URLs must be URL-safe. The default tenant UUID is configurable through `LEGAL_ASSISTANT_DEFAULT_TENANT_ID`.

## Schema and isolation

Revision `0001_database_foundation` creates `tenants`, `users`, `sessions`, `messages`, `refresh_tokens`, and `audit_events`. IDs are UUIDs and timestamps use PostgreSQL `timestamptz`. Foreign keys use database cascades for tenant/user/session ownership.

`messages` contains only `redacted_content`; there is no raw or original content column. `sessions` includes `title`, `summary`, `summary_through_message_id`, and `updated_at`.

RLS policies use transaction-local `app.tenant_id` and `app.user_id`. Callers must use `database_transaction(...)`; it sets both values with `set_config(..., true)` inside the active database transaction. No process-global tenant state is used.

## Commands

Install the development lock:

```powershell
uv pip sync --python backend\.venv\Scripts\python.exe --require-hashes backend\requirements-dev.lock
```

Run the disposable real-PostgreSQL integration suite:

```powershell
.\scripts\test-db.ps1
```

Run all milestone checks:

```powershell
.\scripts\check.ps1
```

Apply or remove the migration manually with the owner URL set:

```powershell
Set-Location backend
alembic upgrade head
alembic downgrade base
```

## TDD evidence

The implementation was driven through observed failures for missing dependency declarations, missing database module boundaries, missing model metadata/ownership fields, missing transaction helpers, missing Alembic configuration, disabled RLS, missing Compose database separation, missing disposable PostgreSQL test orchestration, and missing smoke-test database credentials. Each focused failure was rerun to green before the next behavior was added.
