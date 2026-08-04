"""Real Redis + real Celery worker integration tests (milestone 5).

Run by ``scripts/test-orchestrator.ps1``: it starts disposable PostgreSQL and
Redis containers, applies migrations, then this file spawns and steers a real
Celery worker subprocess (``--pool=solo``) against them. It proves the
acceptance gates that need a real broker and a real worker process:
- end-to-end dispatch through Redis;
- duplicate delivery (same deterministic task id) executes once;
- broker data loss + reconnect does not skip the judgment barrier;
- worker process restart resumes a run from the PostgreSQL checkpointer.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.auth.service import UserIdentity
from app.bootstrap import bootstrap_admin
from app.config import Settings
from app.db.session import create_session_factory
from app.orchestrator.celery_app import dispatch_run
from app.orchestrator.fakes import clear_failpoints_file, set_failpoints_file
from app.orchestrator.service import OrchestrationService
from app.orchestrator.state_machine import (
    RUN_COMPLETED,
    RUN_RETRYING,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL")
APP_DATABASE_URL = os.environ.get("LEGAL_ASSISTANT_TEST_DATABASE_URL")
REDIS_URL = os.environ.get("LEGAL_ASSISTANT_TEST_REDIS_URL")
FAILPOINTS_FILE = os.environ.get("LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct-admin-password"

pytestmark = pytest.mark.skipif(
    not MIGRATION_DATABASE_URL
    or not APP_DATABASE_URL
    or not REDIS_URL
    or not FAILPOINTS_FILE,
    reason="Set the test URLs + failpoints file to run worker integration tests.",
)

WORKER_PYTHON = str(BACKEND_ROOT / ".venv" / "Scripts" / "python.exe")


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL or "")
    return config


class WorkerProcess:
    """A real Celery worker subprocess (solo pool, warning-level logs)."""

    def __init__(self, log_path: Path, env: dict[str, str]) -> None:
        self.log_path = log_path
        self.env = env
        self.process: subprocess.Popen | None = None

    def start(self) -> None:
        log = self.log_path.open("ab")
        self.process = subprocess.Popen(
            [
                WORKER_PYTHON,
                "-m",
                "celery",
                "-A",
                "app.orchestrator.celery_app",
                "worker",
                "--pool=solo",
                "--concurrency=1",
                "--loglevel=warning",
            ],
            cwd=str(BACKEND_ROOT),
            env=self.env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=15)
        self.process = None


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    config = _alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    tenant_id = uuid4()
    settings = Settings(
        database_url=APP_DATABASE_URL,
        migration_database_url=MIGRATION_DATABASE_URL,
        default_tenant_id=tenant_id,
        jwt_secret="orchestrator-worker-secret-with-at-least-32-bytes",
        bootstrap_tenant_name=f"Orchestrator Worker {tenant_id}",
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        bootstrap_admin_display_name="Test Administrator",
        cookie_secure=False,
        orchestration_enabled=True,
        celery_task_always_eager=False,
        celery_broker_url=REDIS_URL or "",
    )
    bootstrap_admin(settings)
    engine = create_engine(APP_DATABASE_URL)
    session_factory = create_session_factory(engine)
    identity = _admin_identity(settings)
    service = OrchestrationService(session_factory)
    if os.path.exists(FAILPOINTS_FILE):
        os.remove(FAILPOINTS_FILE)

    env = dict(os.environ)
    env["LEGAL_ASSISTANT_DATABASE_URL"] = APP_DATABASE_URL or ""
    env["LEGAL_ASSISTANT_CELERY_BROKER_URL"] = REDIS_URL or ""
    env["LEGAL_ASSISTANT_ORCHESTRATION_ENABLED"] = "true"
    env["LEGAL_ASSISTANT_CELERY_TASK_ALWAYS_EAGER"] = "false"
    env["LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE"] = FAILPOINTS_FILE or ""

    tmp = tmp_path_factory.mktemp("orchestrator-worker")
    worker = WorkerProcess(tmp / "worker.log", env)
    worker.start()

    class Harness:
        pass

    harness = Harness()
    harness.settings = settings
    harness.identity = identity
    harness.service = service
    harness.worker = worker
    harness.session_factory = session_factory
    try:
        yield harness
    finally:
        worker.stop()
        engine.dispose()
        command.downgrade(config, "base")


def _admin_identity(settings: Settings) -> UserIdentity:
    engine = create_engine(MIGRATION_DATABASE_URL)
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
    return UserIdentity(id=row[0], tenant_id=row[1], email="", display_name=None)


def _query_scalar(sql: str, tenant_id=None, user_id=None, **params) -> object:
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
            return connection.execute(text(sql), params).scalar()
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


def _wait_status(
    harness, run_id: str, targets: set[str], timeout: float = 120
) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = _run_status(run_id, harness.identity)
        if status in targets:
            return status
        time.sleep(0.5)
    raise TimeoutError(f"Run {run_id} did not reach {targets}; last={status}")


def _wait_event(harness, run_id: str, event_type: str, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = harness.service.list_events(harness.identity, run_id)
        if any(event.event_type == event_type for event in events):
            return
        time.sleep(0.5)
    raise TimeoutError(f"Event {event_type} never appeared for run {run_id}")


def _create_and_dispatch(harness, request: dict):
    run = harness.service.create_run(
        harness.identity, session_id=None, request=request
    )
    dispatch_run(str(run.id), str(harness.identity.tenant_id), str(harness.identity.id))
    return run


def test_worker_executes_run_end_to_end_via_redis(harness):
    run = _create_and_dispatch(harness, {"case_type": "contract"})
    assert _wait_status(harness, str(run.id), {RUN_COMPLETED}) == RUN_COMPLETED
    assert harness.service.count_blackboard_entries(harness.identity, run.id) == 3
    reviews = harness.service.get_reviews(harness.identity, run.id)
    assert len(reviews) == 3
    assert all(review.verdict == "approved" for review in reviews)
    task_events = _query_scalar(
        "SELECT count(*) FROM run_events "
        "WHERE run_id = :id AND event_type = 'task.succeeded'",
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert task_events == 5  # planner + 3 workers + synthesizer


def test_duplicate_delivery_executes_once(harness):
    run = harness.service.create_run(
        harness.identity, session_id=None, request={"case_type": "contract"}
    )
    dispatch_run(str(run.id), str(harness.identity.tenant_id), str(harness.identity.id))
    dispatch_run(str(run.id), str(harness.identity.tenant_id), str(harness.identity.id))
    assert _wait_status(harness, str(run.id), {RUN_COMPLETED}) == RUN_COMPLETED
    assert harness.service.count_blackboard_entries(harness.identity, run.id) == 3
    planner_rows = _query_scalar(
        "SELECT count(*) FROM agent_tasks WHERE run_id = :id AND role = 'planner'",
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert planner_rows == 1
    task_events = _query_scalar(
        "SELECT count(*) FROM run_events "
        "WHERE run_id = :id AND event_type = 'task.succeeded'",
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert task_events == 5


def test_redis_flush_reconnect_keeps_judgment_barrier(harness):
    import redis as redis_client

    broker = redis_client.from_url(REDIS_URL or "")
    run = _create_and_dispatch(harness, {"case_type": "contract"})
    _wait_event(harness, run.id, "stage.running", timeout=60)
    broker.flushdb()  # simulate broker data loss / Redis restart
    broker.close()
    dispatch_run(str(run.id), str(harness.identity.tenant_id), str(harness.identity.id))
    assert _wait_status(harness, str(run.id), {RUN_COMPLETED}) == RUN_COMPLETED
    assert harness.service.count_blackboard_entries(harness.identity, run.id) == 3
    reviews = harness.service.get_reviews(harness.identity, run.id)
    assert len(reviews) == 3
    assert all(review.verdict == "approved" for review in reviews)
    plan_events = _query_scalar(
        "SELECT count(*) FROM run_events "
        "WHERE run_id = :id AND event_type = 'plan.completed'",
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert plan_events == 1
    worker_stage_indexes = _query_scalar(
        """
        SELECT count(DISTINCT s.stage_index)
        FROM agent_tasks t
        JOIN stages s ON s.id = t.stage_id
        WHERE t.run_id = :id AND t.role = 'worker'
        """,
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert worker_stage_indexes == 3  # one judged-into stage at a time
    judge_rows = _query_scalar(
        "SELECT count(*) FROM agent_tasks "
        "WHERE run_id = :id AND role = 'judge'",
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert judge_rows == 3


def test_worker_restart_resumes_run_from_checkpoint(harness):
    run = harness.service.create_run(
        harness.identity, session_id=None, request={"case_type": "contract"}
    )
    set_failpoints_file(str(run.id), {"worker-1"})
    try:
        dispatch_run(
            str(run.id), str(harness.identity.tenant_id), str(harness.identity.id)
        )
        assert _wait_status(harness, str(run.id), {RUN_RETRYING}) == RUN_RETRYING
        harness.worker.stop()
        clear_failpoints_file(str(run.id))
        harness.worker.start()
        dispatch_run(
            str(run.id), str(harness.identity.tenant_id), str(harness.identity.id)
        )
        assert _wait_status(harness, str(run.id), {RUN_COMPLETED}) == RUN_COMPLETED
    finally:
        clear_failpoints_file(str(run.id))
    assert harness.service.count_blackboard_entries(harness.identity, run.id) == 3
    plan_events = _query_scalar(
        "SELECT count(*) FROM run_events "
        "WHERE run_id = :id AND event_type = 'plan.completed'",
        harness.identity.tenant_id,
        harness.identity.id,
        id=str(run.id),
    )
    assert plan_events == 1
    reviews = harness.service.get_reviews(harness.identity, run.id)
    assert len(reviews) == 3
    assert all(review.verdict == "approved" for review in reviews)
