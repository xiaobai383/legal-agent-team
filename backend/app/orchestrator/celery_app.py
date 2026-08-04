"""Celery application and run task (milestone 5).

The API enqueues ``orchestrate_run``; workers consume it and drive the
LangGraph state machine. Delivery is at-least-once: the task id is
deterministic (``orchestrate-run-{run_id}``) so Redis drops duplicate
deliveries, and the graph nodes are idempotent so even a re-delivery after a
crash cannot write the blackboard twice.
"""

from __future__ import annotations

from uuid import UUID

from celery import Celery

from app.config import get_settings
from app.db.session import create_database_engine, create_session_factory
from app.orchestrator.fakes import clear_failpoints
from app.orchestrator.graph import RunGraph, create_checkpointer
from app.orchestrator.logcontext import (
    bind_orchestration_context,
    get_task_logger,
)

logger = get_task_logger(__name__)


def _celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "legal_assistant",
        broker=settings.celery_broker_url,
        backend=settings.celery_result_backend,
        include=["app.orchestrator.celery_app"],
    )
    app.conf.task_always_eager = settings.celery_task_always_eager
    app.conf.task_default_queue = "default"
    app.conf.broker_connection_retry_on_startup = True
    return app


celery_app = _celery_app()

# Settings captured by ``configure_celery`` when the API process dispatches
# eagerly; None inside the real worker subprocess (which reads its own env).
_runtime_settings = None


def configure_celery(settings) -> None:
    """Point the process-level Celery app at the application settings.

    Called by ``create_app`` so per-app settings (eager mode, broker URL)
    drive dispatch in the same process. Also records the settings for eager
    task execution (tests), where the task body must not read env defaults.
    """
    global _runtime_settings
    _runtime_settings = settings
    celery_app.conf.task_always_eager = settings.celery_task_always_eager
    celery_app.conf.broker_url = settings.celery_broker_url
    if settings.celery_result_backend:
        celery_app.conf.result_backend = settings.celery_result_backend


def _task_settings():
    return _runtime_settings or get_settings()


@celery_app.task(name="orchestration.orchestrate_run", bind=True)
def orchestrate_run(
    self,
    run_id: str,
    tenant_id: str,
    user_id: str,
) -> None:
    """Execute (or resume) one run's pipeline inside the worker."""
    settings = _task_settings()
    run_uuid = UUID(run_id)
    with bind_orchestration_context(run_id=run_id, task_id=str(self.request.id)):
        logger.info("worker.task.started")
        engine = create_database_engine(settings.database_url or "")
        session_factory = create_session_factory(engine)
        try:
            checkpointer = None
            if settings.celery_checkpoint_enabled and settings.database_url:
                checkpointer = create_checkpointer(settings.database_url)
            graph = RunGraph(
                session_factory,
                checkpointer=checkpointer,
            )
            graph.invoke(
                run_id=run_uuid,
                tenant_id=UUID(tenant_id),
                user_id=UUID(user_id),
                resume=True,
            )
            logger.info("worker.task.finished")
        finally:
            if checkpointer is not None:
                # PostgresSaver keeps a single psycopg connection open for the
                # process lifetime; close it so no transaction/lock lingers
                # (the checkpointer tables must stay droppable in tests).
                checkpointer.conn.close()
            engine.dispose()


def dispatch_run(run_id: str, tenant_id: str, user_id: str) -> None:
    """Enqueue the run task with a deterministic id (broker-level dedup).

    In eager mode (tests) the task executes inline via ``apply``; otherwise
    ``apply_async`` publishes with a stable per-run task id, so a duplicate
    delivery of the same run is discarded by the broker. Database idempotency
    (unique idempotency keys + conditional task claims) guards the rest.
    """
    args = [run_id, tenant_id, user_id]
    if celery_app.conf.task_always_eager:
        orchestrate_run.apply(args=args)
        return
    orchestrate_run.apply_async(
        args=args,
        task_id=f"orchestrate-run-{run_id}",
        queue="default",
    )
