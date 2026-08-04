"""PostgreSQL integration tests for milestone 5 orchestration.

Runs against the disposable real PostgreSQL from ``scripts/test-db.ps1`` with
Celery in eager mode (no broker needed): full lifecycle, judgment barrier,
idempotency, checkpoint resume, concurrent-run isolation, RLS and SSE.
"""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text

from app.auth.service import UserIdentity
from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.main import create_app
from app.orchestrator.fakes import clear_failpoints, set_failpoints
from app.orchestrator.state_machine import (
    RUN_AWAITING_USER,
    RUN_CANCELLED,
    RUN_COMPLETED,
    RUN_FAILED,
    RUN_RETRYING,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
BOOTSTRAP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct-admin-password"

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL or not APP_DATABASE_URL,
    reason="Set the PostgreSQL test URLs to run orchestration API tests.",
)


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


def _owner_engine():
    return create_engine(MIGRATION_DATABASE_URL)


def _admin_identity(settings: Settings) -> UserIdentity:
    """Owner-side lookup of the bootstrapped admin (users RLS is tenant-only,
    so set the tenant GUC before querying)."""
    engine = _owner_engine()
    try:
        with engine.connect() as connection:
            connection.execute(
                text("SELECT set_config('app.tenant_id', :value, true)"),
                {"value": str(settings.default_tenant_id)},
            )
            row = connection.execute(
                text(
                    "SELECT id, tenant_id FROM users "
                    "WHERE tenant_id = :tenant_id AND email = :email"
                ),
                {"tenant_id": str(settings.default_tenant_id), "email": ADMIN_EMAIL},
            ).one()
    finally:
        engine.dispose()
    return UserIdentity(
        id=row[0],
        tenant_id=row[1],
        email="",
        display_name=None,
    )


@pytest.fixture
def orchestrator_settings(tmp_path):
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="orchestrator-integration-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"Orchestrator Test {tenant_id}",
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="Test Administrator",
        cookie_secure=False,
        orchestration_enabled=True,
        celery_task_always_eager=True,
        celery_broker_url="redis://127.0.0.1:6379/15",
    )
    bootstrap_admin(settings)
    try:
        yield settings
    finally:
        command.downgrade(config, "base")


@pytest.fixture
def second_tenant_settings(orchestrator_settings):
    """A second tenant/user for RLS isolation assertions."""
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="orchestrator-integration-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"Orchestrator Other {tenant_id}",
        bootstrap_admin_email="other@example.com",
        bootstrap_admin_password="other-admin-password-1234",
        bootstrap_admin_display_name="Other Administrator",
        cookie_secure=False,
        orchestration_enabled=True,
        celery_task_always_eager=True,
        celery_broker_url="redis://127.0.0.1:6379/15",
    )
    bootstrap_admin(settings)
    return settings


async def _login(client: AsyncClient, email: str, password: str):
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return response


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["legal_csrf"]}


def _query_scalar(
    sql: str, tenant_id=None, user_id=None, **params
) -> object:
    engine = create_engine(APP_DATABASE_URL)
    try:
        with engine.connect() as connection:
            if tenant_id is not None:
                connection.execute(
                    text("SELECT set_config('app.tenant_id', :v, true)"),
                    {"v": str(tenant_id)},
                )
                connection.execute(
                    text("SELECT set_config('app.user_id', :v, true)"),
                    {"v": str(user_id) if user_id is not None else ""},
                )
            result = connection.execute(text(sql), params)
            return result.scalar()
    finally:
        engine.dispose()


def _query_rows(
    sql: str, tenant_id=None, user_id=None, **params
) -> list[tuple]:
    engine = create_engine(APP_DATABASE_URL)
    try:
        with engine.connect() as connection:
            if tenant_id is not None:
                connection.execute(
                    text("SELECT set_config('app.tenant_id', :v, true)"),
                    {"v": str(tenant_id)},
                )
                connection.execute(
                    text("SELECT set_config('app.user_id', :v, true)"),
                    {"v": str(user_id) if user_id is not None else ""},
                )
            result = connection.execute(text(sql), params)
            return list(result.all())
    finally:
        engine.dispose()


def _run_status(run_id: str, identity: UserIdentity) -> str | None:
    value = _query_scalar(
        "SELECT status FROM runs WHERE id = :id",
        identity.tenant_id,
        identity.id,
        id=run_id,
    )
    return str(value) if value is not None else None


def test_migration_0005_upgrade_and_downgrade(orchestrator_settings):
    config = _alembic_config()
    command.downgrade(config, "0003_document_processing")
    command.upgrade(config, "0005_orchestration_blackboard")
    tables = {
        row[0]
        for row in _query_rows(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        )
    }
    assert {
        "runs",
        "stages",
        "agent_tasks",
        "blackboard_entries",
        "reviews",
        "run_events",
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
    } <= tables
    command.downgrade(config, "0003_document_processing")
    tables_after_downgrade = {
        row[0]
        for row in _query_rows(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        )
    }
    assert "runs" not in tables_after_downgrade
    assert "checkpoints" not in tables_after_downgrade
    command.upgrade(config, "head")


def test_full_run_lifecycle_completes_with_approved_stages(
    orchestrator_settings,
):
    async def scenario():
        app = create_app(orchestrator_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await client.post(
                "/api/v1/runs",
                json={"session_id": None, "request": {"case_type": "contract"}},
                headers=_csrf(client),
            )
            assert response.status_code == 201
            run_id = response.json()["id"]
            assert response.json()["status"] == "QUEUED"

            detail = await client.get(f"/api/v1/runs/{run_id}")
            assert detail.status_code == 200
            body = detail.json()
            assert body["status"] == RUN_COMPLETED
            assert len(body["stages"]) == 3
            assert [stage["name"] for stage in body["stages"]] == [
                "research",
                "analysis",
                "strategy",
            ]
            assert all(stage["status"] == "approved" for stage in body["stages"])
            assert len(body["tasks"]) == 8  # planner + 3 workers + 3 judges + synthesizer
            roles = [task["role"] for task in body["tasks"]]
            assert roles.count("worker") == 3
            assert roles.count("judge") == 3
            assert "planner" in roles
            assert "synthesizer" in roles
            assert len(body["reviews"]) == 3
            assert all(review["verdict"] == "approved" for review in body["reviews"])
            assert body["result"]["stages_synthesized"] == 3

    asyncio.run(scenario())


def test_judgment_rejection_never_creates_next_stage_tasks(
    orchestrator_settings,
):
    async def scenario():
        app = create_app(orchestrator_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await client.post(
                "/api/v1/runs",
                json={
                    "session_id": None,
                    "request": {
                        "case_type": "contract",
                        "reject_stage": "research",
                    },
                },
                headers=_csrf(client),
            )
            assert response.status_code == 201
            run_id = response.json()["id"]
            body = (await client.get(f"/api/v1/runs/{run_id}")).json()
            assert body["status"] == RUN_AWAITING_USER
            assert len(body["stages"]) == 3
            assert body["stages"][0]["status"] == "rejected"
            assert body["stages"][1]["status"] == "pending"
            assert body["stages"][2]["status"] == "pending"
            worker_tasks = [
                task for task in body["tasks"] if task["role"] == "worker"
            ]
            assert len(worker_tasks) == 1  # barrier: only stage 1 ever ran
            review = body["reviews"][0]
            assert review["verdict"] == "rejected"

    asyncio.run(scenario())


def test_judge_failure_marks_run_retrying_without_next_stage(
    orchestrator_settings,
):
    async def scenario():
        app = create_app(orchestrator_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await client.post(
                "/api/v1/runs",
                json={
                    "session_id": None,
                    "request": {
                        "case_type": "contract",
                        "judge_fail_stage": "research",
                    },
                },
                headers=_csrf(client),
            )
            assert response.status_code == 201
            run_id = response.json()["id"]
            body = (await client.get(f"/api/v1/runs/{run_id}")).json()
            assert body["status"] == RUN_RETRYING
            worker_tasks = [
                task for task in body["tasks"] if task["role"] == "worker"
            ]
            assert len(worker_tasks) == 1  # barrier: no next-stage tasks
            judge_tasks = [
                task for task in body["tasks"] if task["role"] == "judge"
            ]
            assert len(judge_tasks) == 1
            assert judge_tasks[0]["status"] == "failed"

    asyncio.run(scenario())


def test_duplicate_delivery_writes_blackboard_once(orchestrator_settings):
    from app.db.session import create_session_factory
    from app.orchestrator.celery_app import celery_app, configure_celery, dispatch_run
    from app.orchestrator.service import OrchestrationService

    configure_celery(orchestrator_settings)
    engine = create_engine(APP_DATABASE_URL)
    session_factory = create_session_factory(engine)
    identity = _admin_identity(orchestrator_settings)
    service = OrchestrationService(session_factory)
    run = service.create_run(
        identity,
        session_id=None,
        request={"case_type": "contract"},
    )
    assert celery_app.conf.task_always_eager is True
    dispatch_run(str(run.id), str(identity.tenant_id), str(identity.id))
    dispatch_run(str(run.id), str(identity.tenant_id), str(identity.id))
    dispatch_run(str(run.id), str(identity.tenant_id), str(identity.id))

    assert _run_status(str(run.id), identity) == RUN_COMPLETED
    assert service.count_blackboard_entries(identity, run.id) == 3
    planner_tasks = _query_scalar(
        "SELECT count(*) FROM agent_tasks WHERE run_id = :id AND role = 'planner'",
        identity.tenant_id,
        identity.id,
        id=str(run.id),
    )
    assert planner_tasks == 1
    engine.dispose()


def test_worker_failure_retries_and_resumes_via_checkpoint(
    orchestrator_settings,
):
    """Simulates a worker crash: stage 1 worker fails (failpoint), the run
    goes RETRYING; a second invocation (fresh graph/engine = process restart)
    resumes and completes without re-planning or duplicating writes."""
    from app.db.session import create_session_factory
    from app.orchestrator.graph import RunGraph
    from app.orchestrator.service import OrchestrationService

    engine = create_engine(APP_DATABASE_URL)
    session_factory = create_session_factory(engine)
    identity = _admin_identity(orchestrator_settings)
    service = OrchestrationService(session_factory)
    run = service.create_run(
        identity, session_id=None, request={"case_type": "contract"}
    )
    set_failpoints(str(run.id), {"worker-1"})
    try:
        graph = RunGraph(session_factory)
        graph.invoke(
            run_id=run.id,
            tenant_id=identity.tenant_id,
            user_id=identity.id,
        )
        assert _run_status(str(run.id), identity) == RUN_RETRYING
        assert service.count_blackboard_entries(identity, run.id) == 0
    finally:
        clear_failpoints(str(run.id))

    fresh_engine = create_engine(APP_DATABASE_URL)
    fresh_factory = create_session_factory(fresh_engine)
    fresh_graph = RunGraph(fresh_factory)
    fresh_graph.invoke(
        run_id=run.id,
        tenant_id=identity.tenant_id,
        user_id=identity.id,
        resume=True,
    )
    assert _run_status(str(run.id), identity) == RUN_COMPLETED
    assert service.count_blackboard_entries(identity, run.id) == 3
    planning_events = _query_scalar(
        "SELECT count(*) FROM run_events WHERE run_id = :id "
        "AND event_type = 'plan.completed'",
        identity.tenant_id,
        identity.id,
        id=str(run.id),
    )
    assert planning_events == 1
    reviews = service.get_reviews(identity, run.id)
    assert len(reviews) == 3
    assert all(review.verdict == "approved" for review in reviews)
    fresh_engine.dispose()
    engine.dispose()


def test_two_concurrent_runs_stay_isolated(orchestrator_settings):
    from app.db.session import create_session_factory
    from app.orchestrator.graph import RunGraph
    from app.orchestrator.service import OrchestrationService

    engine = create_engine(APP_DATABASE_URL)
    session_factory = create_session_factory(engine)
    identity = _admin_identity(orchestrator_settings)
    service = OrchestrationService(session_factory)
    first = service.create_run(
        identity, session_id=None, request={"case_type": "contract"}
    )
    second = service.create_run(
        identity, session_id=None, request={"case_type": "tort"}
    )
    graph = RunGraph(session_factory)

    def run_pipeline(run):
        graph.invoke(
            run_id=run.id,
            tenant_id=identity.tenant_id,
            user_id=identity.id,
        )
        return str(run.id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(run_pipeline, first),
            executor.submit(run_pipeline, second),
        ]
        results = [future.result(timeout=120) for future in futures]

    assert set(results) == {str(first.id), str(second.id)}
    for run in (first, second):
        assert _run_status(str(run.id), identity) == RUN_COMPLETED
        assert service.count_blackboard_entries(identity, run.id) == 3
        events = service.list_events(identity, run.id)
        assert all(event.run_id == run.id for event in events)
        entries_ns = _query_rows(
            "SELECT DISTINCT namespace FROM blackboard_entries WHERE run_id = :id",
            identity.tenant_id,
            identity.id,
            id=str(run.id),
        )
        assert {row[0] for row in entries_ns} == {"research", "analysis", "strategy"}
        other_entries = _query_scalar(
            "SELECT count(*) FROM blackboard_entries WHERE run_id != :id",
            identity.tenant_id,
            identity.id,
            id=str(run.id),
        )
        assert other_entries == 3
    engine.dispose()


def test_sse_streams_stage_and_task_status_until_terminal(
    orchestrator_settings,
):
    async def scenario():
        app = create_app(orchestrator_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await client.post(
                "/api/v1/runs",
                json={"session_id": None, "request": {"case_type": "contract"}},
                headers=_csrf(client),
            )
            run_id = response.json()["id"]
            async with client.stream(
                "GET", f"/api/v1/runs/{run_id}/events"
            ) as stream:
                assert stream.status_code == 200
                assert stream.headers["content-type"].startswith(
                    "text/event-stream"
                )
                chunk = await stream.aread()
            text_chunk = chunk.decode("utf-8")
            assert "event: run.queued" in text_chunk
            assert "event: stage.running" in text_chunk
            assert "event: task.succeeded" in text_chunk
            assert "event: judgment.approved" in text_chunk
            assert "event: stage.approved" in text_chunk
            assert "event: run.terminal" in text_chunk
            assert "COMPLETED" in text_chunk
            assert "password" not in text_chunk.lower()

    asyncio.run(scenario())


def test_sse_after_supports_replay_from_sequence(orchestrator_settings):
    async def scenario():
        app = create_app(orchestrator_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await client.post(
                "/api/v1/runs",
                json={"session_id": None, "request": {"case_type": "contract"}},
                headers=_csrf(client),
            )
            run_id = response.json()["id"]
            async with client.stream(
                "GET", f"/api/v1/runs/{run_id}/events?after=1000"
            ) as stream:
                chunk = (await stream.aread()).decode("utf-8")
            assert chunk.count("event:") <= 1
            assert "event: run.terminal" in chunk

    asyncio.run(scenario())


def test_cancel_run_prevents_further_stages(orchestrator_settings):
    from app.db.session import create_session_factory
    from app.orchestrator.service import OrchestrationService

    engine = create_engine(APP_DATABASE_URL)
    session_factory = create_session_factory(engine)
    identity = _admin_identity(orchestrator_settings)
    service = OrchestrationService(session_factory)
    run = service.create_run(
        identity, session_id=None, request={"case_type": "contract"}
    )

    async def scenario():
        app = create_app(orchestrator_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            await _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await client.post(
                f"/api/v1/runs/{run.id}/cancel", headers=_csrf(client)
            )
            assert response.status_code == 200
            assert response.json()["status"] == RUN_CANCELLED
            detail = (await client.get(f"/api/v1/runs/{run.id}")).json()
            assert detail["status"] == RUN_CANCELLED
            assert len(detail["tasks"]) == 0
            assert len(detail["stages"]) == 0
            second = await client.post(
                f"/api/v1/runs/{run.id}/cancel", headers=_csrf(client)
            )
            assert second.status_code == 409

    asyncio.run(scenario())
    engine.dispose()


def test_runs_are_isolated_by_tenant_and_user(
    orchestrator_settings, second_tenant_settings
):
    identity = _admin_identity(orchestrator_settings)

    async def scenario():
        app = create_app(orchestrator_settings)
        other_app = create_app(second_tenant_settings)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as owner:
            await _login(owner, ADMIN_EMAIL, ADMIN_PASSWORD)
            response = await owner.post(
                "/api/v1/runs",
                json={"session_id": None, "request": {"case_type": "contract"}},
                headers=_csrf(owner),
            )
            run_id = response.json()["id"]
            async with AsyncClient(
                transport=ASGITransport(app=other_app),
                base_url="http://testserver",
            ) as intruder:
                await _login(intruder, "other@example.com", "other-admin-password-1234")
                detail = await intruder.get(f"/api/v1/runs/{run_id}")
                assert detail.status_code == 404
                events = await intruder.get(f"/api/v1/runs/{run_id}/events")
                assert events.status_code == 404
                cancel = await intruder.post(
                    f"/api/v1/runs/{run_id}/cancel", headers=_csrf(intruder)
                )
                assert cancel.status_code == 404
            assert _run_status(run_id, identity) == RUN_COMPLETED

    asyncio.run(scenario())


def test_optimistic_lock_guards_run_transitions(orchestrator_settings):
    """The version column must reject stale updates (0 rows) and concurrent
    cancels must produce exactly one winner."""
    from app.db.session import create_session_factory
    from app.orchestrator.service import OrchestrationService

    engine = create_engine(APP_DATABASE_URL)
    session_factory = create_session_factory(engine)
    identity = _admin_identity(orchestrator_settings)
    service = OrchestrationService(session_factory)
    run = service.create_run(
        identity, session_id=None, request={"case_type": "contract"}
    )
    service.transition_run(identity, run.id, "PLANNING")

    stale_version = _query_scalar(
        "SELECT version FROM runs WHERE id = :id",
        identity.tenant_id,
        identity.id,
        id=str(run.id),
    )
    service.transition_run(identity, run.id, "STAGE_RUNNING")
    updated_version = _query_scalar(
        "SELECT version FROM runs WHERE id = :id",
        identity.tenant_id,
        identity.id,
        id=str(run.id),
    )
    assert updated_version == stale_version + 1

    with _owner_engine().connect() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :v, true)"),
            {"v": str(identity.tenant_id)},
        )
        connection.execute(
            text("SELECT set_config('app.user_id', :v, true)"),
            {"v": str(identity.id)},
        )
        result = connection.execute(
            text(
                "UPDATE runs SET status = 'JUDGING', version = version + 1 "
                "WHERE id = :id AND version = :stale"
            ),
            {"id": str(run.id), "stale": stale_version},
        )
        assert result.rowcount == 0
        result = connection.execute(
            text(
                "UPDATE runs SET status = 'JUDGING', version = version + 1 "
                "WHERE id = :id AND version = :current"
            ),
            {"id": str(run.id), "current": updated_version},
        )
        assert result.rowcount == 1

    cancelled = service.create_run(
        identity, session_id=None, request={"case_type": "contract"}
    )

    def cancel():
        try:
            service.cancel_run(identity, cancelled.id)
            return "ok"
        except ValueError:
            return "already"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(lambda _: cancel(), range(2))
        )
    assert sorted(outcomes) == ["already", "ok"]
    assert _run_status(str(cancelled.id), identity) == RUN_CANCELLED
    engine.dispose()
