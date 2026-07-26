# Milestone 2 Database Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven-development and execute each task with RED, GREEN, and REFACTOR evidence.

**Goal:** Add a PostgreSQL 16, SQLAlchemy 2, Alembic, and transaction-scoped RLS foundation for tenant/user-isolated legal-assistant data without changing legacy business code.

**Architecture:** Alembic runs through an owner-only URL and creates six UUID/timestamptz tables, grants least-privilege access to the fixed `legal_app` role, and enables forced PostgreSQL RLS. The API uses a separate `legal_app` URL and a focused SQLAlchemy transaction context that sets `app.tenant_id` and `app.user_id` with transaction-local `set_config` calls.

**Tech Stack:** Python 3.12, SQLAlchemy 2, Alembic, psycopg 3 with binary and pool extras, PostgreSQL 16, pytest, Docker Compose.

---

### Task 1: Dependency and database contracts

**Files:**
- Modify: `backend/pyproject.toml`
- Replace: `backend/requirements.lock`
- Replace: `backend/requirements-dev.lock`
- Create: `backend/tests/test_database_contract.py`

- [ ] Write tests that parse project metadata and assert SQLAlchemy, Alembic, and psycopg production dependencies, hashed locks, Agno exclusion from production, and Agno retention in development.
- [ ] Run `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_database_contract.py -q` and record the expected missing-dependency failure.
- [ ] Add bounded dependency declarations and regenerate both locks with the existing `uv pip compile --generate-hashes` commands.
- [ ] Reinstall the development lock and rerun the contract test to GREEN.

### Task 2: Settings, models, and transaction interface

**Files:**
- Modify: `backend/app/config.py`
- Create: `backend/app/db/__init__.py`
- Create: `backend/app/db/base.py`
- Create: `backend/app/db/models.py`
- Create: `backend/app/db/session.py`
- Extend: `backend/tests/test_database_contract.py`

- [ ] Add failing tests for separate runtime/migration URLs, configurable default tenant UUID, six model table names, required fields/constraints, absence of raw message fields, and the transaction-context API.
- [ ] Run the focused tests and record the expected missing-module/field failure.
- [ ] Implement typed UUID/timestamptz models with composite ownership constraints, indexes, cascades, and only `redacted_content` on messages.
- [ ] Implement engine/session factories and a context manager that executes transaction-local `set_config` for tenant/user identity.
- [ ] Rerun focused tests to GREEN and refactor only while green.

### Task 3: Alembic schema, RLS, and grants

**Files:**
- Create: `backend/alembic.ini`
- Create: `backend/migrations/env.py`
- Create: `backend/migrations/script.py.mako`
- Create: `backend/migrations/versions/0001_database_foundation.py`
- Create: `backend/tests/test_database_integration.py`

- [ ] Add real-PostgreSQL tests for `upgrade head`, `downgrade base`, table ownership, role flags, six-table schema, message-column privacy, RLS enable/force state, and required policy predicates.
- [ ] Run the integration test against a temporary PostgreSQL instance and record the expected missing-Alembic failure.
- [ ] Implement the initial reversible migration, forced RLS policies, direct table/sequence grants, and default sequence privileges for `legal_app`.
- [ ] Rerun migration/role tests to GREEN.

### Task 4: Tenant isolation and relational behavior

**Files:**
- Extend: `backend/tests/test_database_integration.py`
- Modify as needed: `backend/app/db/models.py`
- Modify as needed: `backend/app/db/session.py`
- Modify as needed: `backend/migrations/versions/0001_database_foundation.py`

- [ ] Add failing real-PostgreSQL tests proving sessions/messages/refresh tokens/audit events cannot cross tenant or user boundaries, users are tenant-scoped, tenants expose only the current tenant, mismatched writes are rejected, duplicate constraints fire, cascades remove children, and session variables disappear after commit.
- [ ] Run each focused test and record the expected isolation/constraint failure before implementation changes.
- [ ] Add only the minimal policy, constraint, cascade, or transaction-context changes needed for GREEN.
- [ ] Rerun all database tests after refactoring.

### Task 5: Compose and operator workflow

**Files:**
- Modify: `docker-compose.yml`
- Create: `docker-compose.test.yml`
- Create: `infra/postgres/init/001-create-app-role.sh`
- Modify: `backend/Dockerfile`
- Modify: `.env.example`
- Create: `scripts/test-db.ps1`
- Modify: `scripts/check.ps1`
- Create: `docs/milestones/02-database-foundation.md`
- Extend: `backend/tests/test_database_contract.py`

- [ ] Add failing source/config tests for a digest-pinned PostgreSQL 16 service, persistent volume, health check, role initializer, owner-only migration service, non-owner API URL, and secret-free examples.
- [ ] Run the contract tests and record the expected missing-Compose behavior.
- [ ] Implement production and disposable test Compose services plus PowerShell orchestration using ephemeral generated test passwords.
- [ ] Rerun contract tests, real database tests, and Compose configuration validation to GREEN.

### Task 6: Verification and commits

**Files:** all files above; no files under `legal_agent_team/` or `legal_corpus/`.

- [ ] Run database contract and real-PostgreSQL integration tests.
- [ ] Run existing backend, frontend test/build/audit, legacy regression, and Compose smoke checks.
- [ ] Inspect `git diff`, tracked files, logs, fixtures, and examples for credentials or unredacted content.
- [ ] Commit focused changes with clear messages and report RED evidence, exact test results, SHAs, changed files, and any concerns.
