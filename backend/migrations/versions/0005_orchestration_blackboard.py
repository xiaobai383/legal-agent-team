"""Add orchestration tables and the LangGraph checkpoint infrastructure.

Revision ID: 0005_orchestration_blackboard
Revises: 0004_legal_corpus_rag (milestone 4, window A)
Create Date: 2026-08-03
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0005_orchestration_blackboard"
down_revision = "0004_legal_corpus_rag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UUID = postgresql.UUID(as_uuid=True)
UTC_TIMESTAMP = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB

_RUN_STATUSES = (
    "'QUEUED'",
    "'PLANNING'",
    "'STAGE_RUNNING'",
    "'JUDGING'",
    "'PAUSED'",
    "'RETRYING'",
    "'SYNTHESIZING'",
    "'COMPLETED'",
    "'AWAITING_USER'",
    "'FAILED'",
    "'CANCELLED'",
)
_STAGE_STATUSES = (
    "'pending'",
    "'running'",
    "'judging'",
    "'approved'",
    "'rejected'",
    "'paused'",
    "'retrying'",
)
_TASK_STATUSES = ("'queued'", "'running'", "'succeeded'", "'failed'", "'cancelled'")
_APPROVAL_STATUSES = ("'pending'", "'approved'", "'rejected'")
_VERDICTS = ("'approved'", "'rejected'")

_ORCHESTRATION_TABLES = (
    "runs",
    "stages",
    "agent_tasks",
    "blackboard_entries",
    "reviews",
    "run_events",
)

_CHECKPOINTER_TABLES = (
    "checkpoint_migrations",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
)


def _identity_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "id",
            UUID,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("created_at", UTC_TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", UTC_TIMESTAMP, server_default=sa.func.now(), nullable=False),
    ]


def _ownership_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=False),
    ]


def _enable_rls() -> None:
    tenant_setting = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    user_setting = "NULLIF(current_setting('app.user_id', true), '')::uuid"
    predicate = f"tenant_id = {tenant_setting} AND user_id = {user_setting}"
    for table_name in _ORCHESTRATION_TABLES:
        op.execute(sa.text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY"))
        op.execute(
            sa.text(
                f"CREATE POLICY {table_name}_isolation ON {table_name} "
                f"USING ({predicate}) WITH CHECK ({predicate})"
            )
        )


def _grant_runtime_access() -> None:
    table_names = ", ".join(_ORCHESTRATION_TABLES)
    op.execute(
        sa.text(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table_names} TO legal_app"
        )
    )
    checkpoint_names = ", ".join(_CHECKPOINTER_TABLES)
    op.execute(
        sa.text(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "
            f"{checkpoint_names} TO legal_app"
        )
    )


def _revoke_runtime_access() -> None:
    table_names = ", ".join(_ORCHESTRATION_TABLES)
    op.execute(
        sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table_names} FROM legal_app")
    )
    checkpoint_names = ", ".join(_CHECKPOINTER_TABLES)
    op.execute(
        sa.text(
            f"REVOKE ALL PRIVILEGES ON TABLE {checkpoint_names} FROM legal_app"
        )
    )


def _checkpointer_tables() -> None:
    """Create the LangGraph PostgresSaver schema in its final form plus the
    internal migration marker, so the runtime ``setup()`` is a no-op."""
    op.create_table(
        "checkpoint_migrations",
        sa.Column("v", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("v", name="pk_checkpoint_migrations"),
    )
    for version in range(10):
        op.execute(
            sa.text(
                f"INSERT INTO checkpoint_migrations (v) VALUES ({version}) "
                "ON CONFLICT (v) DO NOTHING"
            )
        )
    op.create_table(
        "checkpoints",
        sa.Column("thread_id", sa.Text(), nullable=False),
        sa.Column(
            "checkpoint_ns",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("checkpoint_id", sa.Text(), nullable=False),
        sa.Column("parent_checkpoint_id", sa.Text(), nullable=True),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("checkpoint", JSONB, nullable=False),
        sa.Column(
            "metadata",
            JSONB,
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "checkpoint_id",
            name="pk_checkpoints",
        ),
    )
    op.create_table(
        "checkpoint_blobs",
        sa.Column("thread_id", sa.Text(), nullable=False),
        sa.Column(
            "checkpoint_ns",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("blob", sa.LargeBinary(), nullable=True),
        sa.PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "channel",
            "version",
            name="pk_checkpoint_blobs",
        ),
    )
    op.create_table(
        "checkpoint_writes",
        sa.Column("thread_id", sa.Text(), nullable=False),
        sa.Column(
            "checkpoint_ns",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("checkpoint_id", sa.Text(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("blob", sa.LargeBinary(), nullable=False),
        sa.Column(
            "task_path",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "checkpoint_id",
            "task_id",
            "idx",
            name="pk_checkpoint_writes",
        ),
    )
    op.create_index(
        "checkpoints_thread_id_idx", "checkpoints", ["thread_id"]
    )
    op.create_index(
        "checkpoint_blobs_thread_id_idx", "checkpoint_blobs", ["thread_id"]
    )
    op.create_index(
        "checkpoint_writes_thread_id_idx", "checkpoint_writes", ["thread_id"]
    )


def upgrade() -> None:
    op.create_table(
        "runs",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("session_id", UUID, nullable=True),
        sa.Column("request", JSONB, nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'QUEUED'"),
            nullable=False,
        ),
        sa.Column(
            "stage_index", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "version", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("failure_reason", sa.String(length=500), nullable=True),
        sa.Column("result", JSONB, nullable=True),
        sa.Column("started_at", UTC_TIMESTAMP, nullable=True),
        sa.Column("finished_at", UTC_TIMESTAMP, nullable=True),
        sa.CheckConstraint(
            f"status IN ({', '.join(_RUN_STATUSES)})", name="ck_runs_run_status"
        ),
        sa.CheckConstraint(
            "stage_index >= 0", name="ck_runs_run_stage_index_non_negative"
        ),
        sa.CheckConstraint(
            "version >= 0", name="ck_runs_run_version_non_negative"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_runs_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_runs_tenant_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_runs"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "id", name="uq_runs_tenant_id"
        ),
    )
    op.create_index(
        "ix_runs_tenant_user_updated",
        "runs",
        ["tenant_id", "user_id", "updated_at"],
    )

    op.create_table(
        "stages",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("stage_index", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "version", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("started_at", UTC_TIMESTAMP, nullable=True),
        sa.Column("finished_at", UTC_TIMESTAMP, nullable=True),
        sa.CheckConstraint(
            f"status IN ({', '.join(_STAGE_STATUSES)})", name="ck_stages_stage_status"
        ),
        sa.CheckConstraint(
            "stage_index >= 1", name="ck_stages_stage_index_positive"
        ),
        sa.CheckConstraint(
            "version >= 0", name="ck_stages_stage_version_non_negative"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_stages_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id"],
            ["runs.tenant_id", "runs.user_id", "runs.id"],
            name="fk_stages_tenant_id_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stages"),
        sa.UniqueConstraint(
            "run_id", "stage_index", name="uq_stages_run_id_stage_index"
        ),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "run_id", "id", name="uq_stages_tenant_id"
        ),
    )
    op.create_index(
        "ix_stages_tenant_user_run",
        "stages",
        ["tenant_id", "user_id", "run_id", "stage_index"],
    )

    op.create_table(
        "agent_tasks",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("stage_id", UUID, nullable=True),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("input_payload", JSONB, nullable=True),
        sa.Column("output_payload", JSONB, nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column(
            "version", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.CheckConstraint(
            f"status IN ({', '.join(_TASK_STATUSES)})", name="ck_agent_tasks_agent_task_status"
        ),
        sa.CheckConstraint(
            "version >= 0", name="ck_agent_tasks_agent_task_version_non_negative"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_agent_tasks_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id", "stage_id"],
            ["stages.tenant_id", "stages.user_id", "stages.run_id", "stages.id"],
            name="fk_agent_tasks_tenant_id_stages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_agent_tasks"),
        sa.UniqueConstraint(
            "run_id", "idempotency_key", name="uq_agent_tasks_run_id_key"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "run_id",
            "stage_id",
            "id",
            name="uq_agent_tasks_tenant_id",
        ),
    )
    op.create_index(
        "ix_agent_tasks_tenant_user_run",
        "agent_tasks",
        ["tenant_id", "user_id", "run_id", "stage_id"],
    )

    op.create_table(
        "blackboard_entries",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("stage_id", UUID, nullable=False),
        sa.Column("task_id", UUID, nullable=False),
        sa.Column("namespace", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("author", sa.String(length=120), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "approval_status",
            sa.String(length=30),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.CheckConstraint(
            f"approval_status IN ({', '.join(_APPROVAL_STATUSES)})",
            name="ck_blackboard_entries_blackboard_entry_approval_status",
        ),
        sa.CheckConstraint(
            "version >= 1", name="ck_blackboard_entries_blackboard_entry_version_positive"
        ),
        sa.CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'",
            name="ck_blackboard_entries_blackboard_entry_content_hash_sha256",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_blackboard_entries_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id"],
            ["runs.tenant_id", "runs.user_id", "runs.id"],
            name="fk_blackboard_entries_tenant_id_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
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
        sa.PrimaryKeyConstraint("id", name="pk_blackboard_entries"),
        sa.UniqueConstraint(
            "run_id", "idempotency_key", name="uq_blackboard_entries_run_id_key"
        ),
    )
    op.create_index(
        "ix_blackboard_entries_run_ns_version",
        "blackboard_entries",
        ["run_id", "namespace", "version"],
    )
    op.create_index(
        "ix_blackboard_entries_tenant_user_run",
        "blackboard_entries",
        ["tenant_id", "user_id", "run_id"],
    )

    op.create_table(
        "reviews",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("stage_id", UUID, nullable=False),
        sa.Column("judge", sa.String(length=120), nullable=False),
        sa.Column("verdict", sa.String(length=30), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.CheckConstraint(
            f"verdict IN ({', '.join(_VERDICTS)})", name="ck_reviews_review_verdict"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_reviews_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id", "stage_id"],
            ["stages.tenant_id", "stages.user_id", "stages.run_id", "stages.id"],
            name="fk_reviews_tenant_id_stages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_reviews"),
        sa.UniqueConstraint(
            "run_id", "idempotency_key", name="uq_reviews_run_id_key"
        ),
    )
    op.create_index(
        "ix_reviews_tenant_user_run",
        "reviews",
        ["tenant_id", "user_id", "run_id", "stage_id"],
    )

    op.create_table(
        "run_events",
        *_identity_columns(),
        *_ownership_columns(),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column(
            "payload",
            JSONB,
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sequence >= 1", name="ck_run_events_run_event_sequence_positive"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_run_events_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "run_id"],
            ["runs.tenant_id", "runs.user_id", "runs.id"],
            name="fk_run_events_tenant_id_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_run_events"),
    )
    op.create_index(
        "ix_run_events_run_sequence", "run_events", ["run_id", "sequence"]
    )
    op.create_index(
        "ix_run_events_tenant_user_run",
        "run_events",
        ["tenant_id", "user_id", "run_id"],
    )

    _checkpointer_tables()
    _enable_rls()
    _grant_runtime_access()


def downgrade() -> None:
    _revoke_runtime_access()
    op.drop_index("ix_run_events_tenant_user_run", table_name="run_events")
    op.drop_index("ix_run_events_run_sequence", table_name="run_events")
    op.drop_table("run_events")
    op.drop_index("ix_reviews_tenant_user_run", table_name="reviews")
    op.drop_table("reviews")
    op.drop_index("ix_blackboard_entries_tenant_user_run", table_name="blackboard_entries")
    op.drop_index("ix_blackboard_entries_run_ns_version", table_name="blackboard_entries")
    op.drop_table("blackboard_entries")
    op.drop_index("ix_agent_tasks_tenant_user_run", table_name="agent_tasks")
    op.drop_table("agent_tasks")
    op.drop_index("ix_stages_tenant_user_run", table_name="stages")
    op.drop_table("stages")
    op.drop_index("ix_runs_tenant_user_updated", table_name="runs")
    op.drop_table("runs")
    op.drop_index("checkpoint_writes_thread_id_idx", table_name="checkpoint_writes")
    op.drop_index("checkpoint_blobs_thread_id_idx", table_name="checkpoint_blobs")
    op.drop_index("checkpoints_thread_id_idx", table_name="checkpoints")
    op.drop_table("checkpoint_writes")
    op.drop_table("checkpoint_blobs")
    op.drop_table("checkpoints")
    op.drop_table("checkpoint_migrations")
