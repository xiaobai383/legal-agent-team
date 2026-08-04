"""LangGraph run graph with a PostgreSQL checkpointer (milestone 5).

The graph is a thin driver over :class:`OrchestrationService`: every node is
idempotent and DB-driven, so invoking the graph with the same ``thread_id``
after a crash resumes from the persisted checkpoint without re-doing work.
The checkpointer tables are created by migration ``0005`` (legal_owner), and
``legal_app`` has DML grants on them; the runtime uses ``setup()`` only as a
no-op safety net.
"""

from __future__ import annotations

from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.postgres import PostgresSaver

from psycopg import Connection as PsycopgConnection
import psycopg

from app.auth.service import UserIdentity
from app.db.session import sessionmaker
from app.orchestrator.logcontext import bind_orchestration_context, get_task_logger
from app.orchestrator.service import OrchestrationService

logger = get_task_logger(__name__)


class RunGraphState(TypedDict, total=False):
    run_id: str
    tenant_id: str
    user_id: str


class RunGraph:
    """One LangGraph state machine per run; checkpoints live in PostgreSQL."""

    def __init__(
        self,
        session_factory: sessionmaker,
        *,
        checkpointer: PostgresSaver | None = None,
        service: OrchestrationService | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.service = service or OrchestrationService(session_factory)
        self._checkpointer = checkpointer
        self._graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(RunGraphState)
        builder.add_node("plan", self._node_plan)
        builder.add_node("run_stage", self._node_run_stage)
        builder.add_node("judge", self._node_judge)
        builder.add_node("synthesize", self._node_synthesize)
        builder.add_edge(START, "plan")
        builder.add_conditional_edges("plan", self._route)
        builder.add_conditional_edges("run_stage", self._route)
        builder.add_conditional_edges("judge", self._route)
        builder.add_conditional_edges("synthesize", self._route)
        return builder.compile(checkpointer=self._checkpointer)

    def _route(self, state: RunGraphState) -> str:
        service = self.service
        identity = self._identity(state)
        run_id = UUID(state["run_id"])
        node = service.next_node(identity, run_id)
        return node if node in ("plan", "run_stage", "judge", "synthesize") else END

    def _identity(self, state: RunGraphState) -> UserIdentity:
        return UserIdentity(
            id=UUID(state["user_id"]),
            tenant_id=UUID(state["tenant_id"]),
            email="",
            display_name=None,
        )

    def _node_plan(self, state: RunGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        with bind_orchestration_context(run_id=str(run_id)):
            logger.info("graph.node.plan", extra={"stage": "plan"})
            self.service.planning_step(self._identity(state), run_id)
        return {}

    def _node_run_stage(self, state: RunGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        with bind_orchestration_context(run_id=str(run_id)):
            logger.info("graph.node.run_stage")
            self.service.run_stage_step(self._identity(state), run_id)
        return {}

    def _node_judge(self, state: RunGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        with bind_orchestration_context(run_id=str(run_id)):
            logger.info("graph.node.judge")
            self.service.judge_stage_step(self._identity(state), run_id)
        return {}

    def _node_synthesize(self, state: RunGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        with bind_orchestration_context(run_id=str(run_id)):
            logger.info("graph.node.synthesize")
            self.service.synthesize_step(self._identity(state), run_id)
        return {}

    def invoke(
        self,
        *,
        run_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
        resume: bool = False,
    ) -> Any:
        """Start (or resume, when ``resume`` is set) the run pipeline."""
        state: RunGraphState = {
            "run_id": str(run_id),
            "tenant_id": str(tenant_id),
            "user_id": str(user_id),
        }
        config = {"configurable": {"thread_id": str(run_id)}}
        return self._graph.invoke(state, config=config)


def create_checkpointer(database_url: str) -> PostgresSaver:
    """Open a PostgreSQL checkpointer connection.

    The checkpointer tables are created and granted to ``legal_app`` by
    migration ``0005``; the runtime never runs DDL (``legal_app`` must not
    hold schema ``CREATE``), so ``setup()`` is intentionally not called.
    """
    driverless = database_url.replace("postgresql+psycopg://", "postgresql://")
    connection: PsycopgConnection = psycopg.connect(driverless)
    return PostgresSaver(connection)
