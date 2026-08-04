"""Orchestration models (milestone 5): runs, stages, agent_tasks,
blackboard_entries, reviews, run_events.

Every table carries tenant/user identity and enforces RLS exactly like the
milestone 2/3 tables. ``version`` columns are the optimistic-lock fields used
instead of global singletons or thread locks.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.mixins import _UUIDTimestampModel
from app.orchestrator.state_machine import (
    ALL_APPROVAL_STATUSES,
    ALL_RUN_STATUSES,
    ALL_STAGE_STATUSES,
    ALL_TASK_STATUSES,
    ALL_VERDICTS,
)

_RUN_STATUS_SQL = ", ".join(f"'{value}'" for value in sorted(ALL_RUN_STATUSES))
_STAGE_STATUS_SQL = ", ".join(f"'{value}'" for value in sorted(ALL_STAGE_STATUSES))
_TASK_STATUS_SQL = ", ".join(f"'{value}'" for value in sorted(ALL_TASK_STATUSES))
_APPROVAL_SQL = ", ".join(f"'{value}'" for value in sorted(ALL_APPROVAL_STATUSES))
_VERDICT_SQL = ", ".join(f"'{value}'" for value in sorted(ALL_VERDICTS))


class Run(_UUIDTimestampModel):
    """One orchestration run: a user request executed through the pipeline."""

    __tablename__ = "runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_runs_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_runs_tenant_id_users",
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "user_id", "id", name="uq_runs_tenant_id"),
        CheckConstraint(
            f"status IN ({_RUN_STATUS_SQL})", name="run_status"
        ),
        CheckConstraint("stage_index >= 0", name="run_stage_index_non_negative"),
        CheckConstraint("version >= 0", name="run_version_non_negative"),
        Index("ix_runs_tenant_user_updated", "tenant_id", "user_id", "updated_at"),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    request: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'QUEUED'")
    )
    stage_index: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    failure_reason: Mapped[str | None] = mapped_column(String(500))
    result: Mapped[dict | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Stage(_UUIDTimestampModel):
    """One planned stage of a run, ordered by ``stage_index``."""

    __tablename__ = "stages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_stages_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id"],
            ["runs.tenant_id", "runs.user_id", "runs.id"],
            name="fk_stages_tenant_id_runs",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "run_id", "stage_index", name="uq_stages_run_id_stage_index"
        ),
        UniqueConstraint(
            "tenant_id", "user_id", "run_id", "id", name="uq_stages_tenant_id"
        ),
        CheckConstraint(
            f"status IN ({_STAGE_STATUS_SQL})", name="stage_status"
        ),
        CheckConstraint("stage_index >= 1", name="stage_index_positive"),
        CheckConstraint("version >= 0", name="stage_version_non_negative"),
        Index(
            "ix_stages_tenant_user_run",
            "tenant_id",
            "user_id",
            "run_id",
            "stage_index",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    stage_index: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'pending'")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentTask(_UUIDTimestampModel):
    """One unit of work for one role (planner/worker/judge/synthesizer).

    ``idempotency_key`` is unique per run, so a duplicate delivery resolves to
    the existing row and never executes twice.
    """

    __tablename__ = "agent_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_agent_tasks_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id", "stage_id"],
            ["stages.tenant_id", "stages.user_id", "stages.run_id", "stages.id"],
            name="fk_agent_tasks_tenant_id_stages",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "run_id", "idempotency_key", name="uq_agent_tasks_run_id_key"
        ),
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "run_id",
            "stage_id",
            "id",
            name="uq_agent_tasks_tenant_id",
        ),
        CheckConstraint(
            f"status IN ({_TASK_STATUS_SQL})", name="agent_task_status"
        ),
        CheckConstraint("version >= 0", name="agent_task_version_non_negative"),
        Index(
            "ix_agent_tasks_tenant_user_run",
            "tenant_id",
            "user_id",
            "run_id",
            "stage_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    # NULL for planner/synthesizer tasks that are not bound to one stage.
    stage_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'queued'")
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    input_payload: Mapped[dict | None] = mapped_column(JSONB)
    output_payload: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )


class BlackboardEntry(_UUIDTimestampModel):
    """One blackboard write. ``version`` is the optimistic ordering field
    within (run, namespace); ``content_hash`` is the SHA-256 digest of the
    canonical payload; ``approval_status`` gates what later stages may read.
    """

    __tablename__ = "blackboard_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_blackboard_entries_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id"],
            ["runs.tenant_id", "runs.user_id", "runs.id"],
            name="fk_blackboard_entries_tenant_id_runs",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id", "stage_id", "task_id"],
            [
                "agent_tasks.tenant_id",
                "agent_tasks.user_id",
                "agent_tasks.run_id",
                "agent_tasks.stage_id",
                "agent_tasks.id",
            ],
            name="fk_blackboard_entries_tenant_id_agent_tasks",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "run_id", "idempotency_key", name="uq_blackboard_entries_run_id_key"
        ),
        CheckConstraint(
            f"approval_status IN ({_APPROVAL_SQL})",
            name="blackboard_entry_approval_status",
        ),
        CheckConstraint("version >= 1", name="blackboard_entry_version_positive"),
        CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'",
            name="blackboard_entry_content_hash_sha256",
        ),
        Index(
            "ix_blackboard_entries_run_ns_version",
            "run_id",
            "namespace",
            "version",
        ),
        Index(
            "ix_blackboard_entries_tenant_user_run",
            "tenant_id",
            "user_id",
            "run_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    stage_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    task_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    namespace: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    author: Mapped[str] = mapped_column(String(120), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'pending'")
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class Review(_UUIDTimestampModel):
    """A judge's verdict over one stage's output."""

    __tablename__ = "reviews"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_reviews_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id", "stage_id"],
            ["stages.tenant_id", "stages.user_id", "stages.run_id", "stages.id"],
            name="fk_reviews_tenant_id_stages",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "run_id", "idempotency_key", name="uq_reviews_run_id_key"
        ),
        CheckConstraint(
            f"verdict IN ({_VERDICT_SQL})", name="review_verdict"
        ),
        Index(
            "ix_reviews_tenant_user_run",
            "tenant_id",
            "user_id",
            "run_id",
            "stage_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    stage_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    judge: Mapped[str] = mapped_column(String(120), nullable=False)
    verdict: Mapped[str] = mapped_column(String(30), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500))
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)


class RunEvent(_UUIDTimestampModel):
    """Ordered, per-run event stream consumed by the SSE endpoint."""

    __tablename__ = "run_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_run_events_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id"],
            ["runs.tenant_id", "runs.user_id", "runs.id"],
            name="fk_run_events_tenant_id_runs",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "sequence >= 1", name="run_event_sequence_positive"
        ),
        Index("ix_run_events_run_sequence", "run_id", "sequence"),
        Index(
            "ix_run_events_tenant_user_run",
            "tenant_id",
            "user_id",
            "run_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(120), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
