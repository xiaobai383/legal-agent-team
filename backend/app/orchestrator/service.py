"""Run lifecycle orchestration (milestone 5).

Implements the persisted blackboard pipeline over plain database transactions
with optimistic-locking ``version`` columns — no global singletons, no thread
locks. The judgment barrier is structural: the only code path that creates
next-stage tasks runs after a stage was judged and approved, and every step
re-checks run/stage state before acting, so a crashed or duplicated worker can
never skip the barrier.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.auth.service import UserIdentity
from app.db.models.orchestrator import (
    AgentTask,
    BlackboardEntry,
    Review,
    Run,
    RunEvent,
    Stage,
)
from app.db.session import database_transaction
from app.orchestrator.blackboard import BlackboardService, idempotency_key
from app.orchestrator.fakes import (
    FakeJudge,
    FakePlanner,
    FakeSynthesizer,
    FakeWorker,
)
from app.orchestrator.state_machine import (
    APPROVAL_APPROVED,
    APPROVAL_PENDING,
    APPROVAL_REJECTED,
    RUN_AWAITING_USER,
    RUN_CANCELLED,
    RUN_COMPLETED,
    RUN_FAILED,
    RUN_JUDGING,
    RUN_PAUSED,
    RUN_PLANNING,
    RUN_QUEUED,
    RUN_RETRYING,
    RUN_STAGE_RUNNING,
    RUN_SYNTHESIZING,
    STAGE_APPROVED,
    STAGE_JUDGING,
    STAGE_PENDING,
    STAGE_REJECTED,
    STAGE_RETRYING,
    STAGE_RUNNING,
    TASK_CANCELLED,
    TASK_FAILED,
    TASK_QUEUED,
    TASK_RUNNING,
    TASK_SUCCEEDED,
    TERMINAL_RUN_STATUSES,
    VERDICT_APPROVED,
    VERDICT_REJECTED,
    assert_legal_transition,
)


class RunNotFoundError(Exception):
    pass


class OptimisticLockError(Exception):
    pass


class OrchestrationService:
    """Owns the run lifecycle; each step is idempotent and re-entrant."""

    def __init__(
        self,
        session_factory: sessionmaker[OrmSession],
        *,
        planner: FakePlanner | None = None,
        worker: FakeWorker | None = None,
        judge: FakeJudge | None = None,
        synthesizer: FakeSynthesizer | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.blackboard = BlackboardService(session_factory)
        self.planner = planner or FakePlanner()
        self.worker = worker or FakeWorker()
        self.judge = judge or FakeJudge()
        self.synthesizer = synthesizer or FakeSynthesizer()

    # ------------------------------------------------------------------
    # Read side
    # ------------------------------------------------------------------
    def get_run(self, identity: UserIdentity, run_id: UUID) -> Run:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = database.scalar(select(Run).where(Run.id == run_id))
            if run is None:
                raise RunNotFoundError
            database.expunge(run)
            return run

    def list_events(
        self,
        identity: UserIdentity,
        run_id: UUID,
        *,
        after_sequence: int = 0,
        limit: int = 500,
    ) -> list[RunEvent]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = database.scalar(select(Run).where(Run.id == run_id))
            if run is None:
                raise RunNotFoundError
            rows = list(
                database.scalars(
                    select(RunEvent)
                    .where(
                        RunEvent.run_id == run_id,
                        RunEvent.sequence > after_sequence,
                    )
                    .order_by(RunEvent.sequence.asc())
                    .limit(limit)
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def get_reviews(
        self, identity: UserIdentity, run_id: UUID
    ) -> list[Review]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            rows = list(
                database.scalars(
                    select(Review)
                    .where(Review.run_id == run_id)
                    .order_by(Review.created_at.asc())
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def list_stages(self, identity: UserIdentity, run_id: UUID) -> list[Stage]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = database.scalar(select(Run).where(Run.id == run_id))
            if run is None:
                raise RunNotFoundError
            rows = list(
                database.scalars(
                    select(Stage)
                    .where(Stage.run_id == run_id)
                    .order_by(Stage.stage_index.asc())
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def list_tasks(self, identity: UserIdentity, run_id: UUID) -> list[AgentTask]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = database.scalar(select(Run).where(Run.id == run_id))
            if run is None:
                raise RunNotFoundError
            rows = list(
                database.scalars(
                    select(AgentTask)
                    .where(AgentTask.run_id == run_id)
                    .order_by(AgentTask.created_at.asc())
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def count_agent_tasks(
        self, identity: UserIdentity, run_id: UUID
    ) -> int:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            return (
                database.scalar(
                    select(func.count(AgentTask.id)).where(
                        AgentTask.run_id == run_id
                    )
                )
                or 0
            )

    def count_blackboard_entries(
        self, identity: UserIdentity, run_id: UUID
    ) -> int:
        return self.blackboard.count_entries(identity, run_id=run_id)

    # ------------------------------------------------------------------
    # API-side lifecycle
    # ------------------------------------------------------------------
    def create_run(
        self,
        identity: UserIdentity,
        *,
        session_id: UUID | None,
        request: dict,
    ) -> Run:
        if not isinstance(request, dict) or not request:
            raise ValueError("Run request must be a non-empty object")
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = Run(
                tenant_id=identity.tenant_id,
                user_id=identity.id,
                session_id=session_id,
                request=request,
                status=RUN_QUEUED,
                stage_index=0,
                version=0,
            )
            database.add(run)
            database.flush()
            self._record_event(
                database, run, "run.queued", {"run_id": str(run.id)}
            )
            database.expunge(run)
            return run

    def cancel_run(
        self, identity: UserIdentity, run_id: UUID
    ) -> Run:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            if run.status in TERMINAL_RUN_STATUSES:
                raise ValueError("Run is already in a terminal state")
            self._transition_run(database, run, RUN_CANCELLED)
            self._mark_queued_tasks_cancelled(database, run_id)
            self._record_event(
                database, run, "run.cancelled", {"run_id": str(run.id)}
            )
            database.expunge(run)
            return run

    def transition_run(
        self, identity: UserIdentity, run_id: UUID, following: str
    ) -> None:
        """Exposed for the optimistic-lock conflict tests and maintenance."""
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            self._transition_run(database, run, following)

    def next_node(self, identity: UserIdentity, run_id: UUID) -> str:
        """Routing decision based on the persisted run/stage state.

        PAUSED/RETRYING park the invocation (END): a failed judgment or worker
        can never create next-stage work inside the same invocation. A fresh
        dispatch — e.g. after a worker restart or a broker reconnect —
        resumes through ``planning_step``, which re-checks the barrier before
        any new stage work is created.
        """
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            if run.status in (RUN_QUEUED, RUN_PLANNING):
                return "plan"
            if run.status == RUN_STAGE_RUNNING:
                return "run_stage"
            if run.status == RUN_JUDGING:
                return "judge"
            if run.status == RUN_SYNTHESIZING:
                return "synthesize"
            return "END"

    # ------------------------------------------------------------------
    # Graph node steps (idempotent)
    # ------------------------------------------------------------------
    def planning_step(self, identity: UserIdentity, run_id: UUID) -> None:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            if run.status in (RUN_PAUSED, RUN_RETRYING):
                # Resume after a parked run: the invocation ends at the
                # failure point and a fresh dispatch continues here. The
                # judgment barrier is re-checked by the stage nodes.
                self._transition_run(database, run, RUN_STAGE_RUNNING)
                self._record_event(
                    database,
                    run,
                    "run.resumed",
                    {
                        "run_id": str(run.id),
                        "stage_index": run.stage_index,
                    },
                )
                return
            if run.status not in (RUN_QUEUED, RUN_PLANNING):
                return
            if run.status == RUN_QUEUED:
                self._transition_run(database, run, RUN_PLANNING)
                self._record_event(
                    database, run, "run.planning", {"run_id": str(run.id)}
                )
            planner_task = self._ensure_task(
                database,
                run,
                stage_id=None,
                role="planner",
                key=idempotency_key(str(run.id), "plan", "planner"),
                input_payload={"run_id": str(run.id), **run.request},
            )
            try:
                if planner_task.status != TASK_SUCCEEDED:
                    self._claim_and_execute(
                        database,
                        run,
                        planner_task,
                        execute=lambda task: self._run_planner(database, run, task),
                    )
            except Exception as exc:
                self._mark_task_failed(database, planner_task)
                self._transition_run(database, run, RUN_FAILED)
                self._record_event(
                    database,
                    run,
                    "run.failed",
                    {
                        "run_id": str(run.id),
                        "error_class": type(exc).__name__,
                    },
                )
                return
            plan = (planner_task.output_payload or {}).get("plan", [])
            self._ensure_plan_stages(database, run, plan)
            self._record_event(
                database,
                run,
                "plan.completed",
                {"run_id": str(run.id), "stages": plan},
            )
            if run.status == RUN_PLANNING:
                first_stage = self._stage_by_index(database, run, 1)
                if first_stage is not None:
                    self._transition_run(database, run, RUN_STAGE_RUNNING)
                    # Assign after the transition: _transition_run expires the
                    # ORM instance and would otherwise discard this change.
                    run.stage_index = 1
                    self._stage_started(database, run, first_stage)

    def run_stage_step(self, identity: UserIdentity, run_id: UUID) -> None:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            if run.status not in (
                RUN_STAGE_RUNNING,
                RUN_PAUSED,
                RUN_RETRYING,
            ):
                return
            if run.status in (RUN_PAUSED, RUN_RETRYING):
                self._transition_run(database, run, RUN_STAGE_RUNNING)
            stage = self._current_stage(database, run)
            if stage is None or stage.status in (STAGE_APPROVED, STAGE_REJECTED):
                return
            if stage.status == STAGE_PENDING:
                self._stage_started(database, run, stage)
            worker_task = self._ensure_task(
                database,
                run,
                stage_id=stage.id,
                role="worker",
                key=idempotency_key(
                    str(run.id), f"stage:{stage.stage_index}", "worker"
                ),
                input_payload={
                    "run_id": str(run.id),
                    "stage": stage.name,
                    "stage_index": stage.stage_index,
                    "request": run.request,
                    "approved_snapshot": self._snapshot_payloads(
                        database, run, stage
                    ),
                },
            )
            try:
                if worker_task.status != TASK_SUCCEEDED:
                    self._claim_and_execute(
                        database,
                        run,
                        worker_task,
                        execute=lambda task: self._run_stage_worker(
                            database, run, stage, task
                        ),
                    )
            except Exception as exc:
                self._mark_stage_retrying(database, run, stage, exc)
                return
            if run.status == RUN_STAGE_RUNNING:
                self._transition_run(database, run, RUN_JUDGING)
                self._mark_stage_judging(database, stage)
                self._record_event(
                    database,
                    run,
                    "stage.judging",
                    {
                        "run_id": str(run.id),
                        "stage_index": stage.stage_index,
                    },
                )

    def judge_stage_step(self, identity: UserIdentity, run_id: UUID) -> None:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            if run.status not in (RUN_JUDGING, RUN_PAUSED, RUN_RETRYING):
                return
            if run.status in (RUN_PAUSED, RUN_RETRYING):
                self._transition_run(database, run, RUN_JUDGING)
            stage = self._current_stage(database, run)
            if stage is None or stage.status in (STAGE_APPROVED, STAGE_REJECTED):
                return
            judge_task = self._ensure_task(
                database,
                run,
                stage_id=stage.id,
                role="judge",
                key=idempotency_key(
                    str(run.id), f"stage:{stage.stage_index}", "judge"
                ),
                input_payload={
                    "run_id": str(run.id),
                    "stage_index": stage.stage_index,
                },
            )
            try:
                if judge_task.status != TASK_SUCCEEDED:
                    self._claim_and_execute(
                        database,
                        run,
                        judge_task,
                        execute=lambda task: self._run_stage_judge(
                            database, run, stage, task
                        ),
                    )
            except Exception as exc:
                self._mark_stage_retrying(database, run, stage, exc)
                return
            review = self._review_for_stage(database, run, stage)
            if review is None:
                return
            self._apply_verdict(database, run, stage, review)

    def synthesize_step(self, identity: UserIdentity, run_id: UUID) -> None:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            run = self._lock_run(database, run_id)
            if run.status != RUN_SYNTHESIZING:
                return
            synth_task = self._ensure_task(
                database,
                run,
                stage_id=None,
                role="synthesizer",
                key=idempotency_key(str(run.id), "synthesize", "synthesizer"),
                input_payload={"run_id": str(run.id)},
            )
            try:
                if synth_task.status != TASK_SUCCEEDED:
                    self._claim_and_execute(
                        database,
                        run,
                        synth_task,
                        execute=lambda task: self._run_synthesizer(
                            database, run, task
                        ),
                    )
            except Exception as exc:
                self._mark_task_failed(database, synth_task, exc)
                self._transition_run(database, run, RUN_FAILED)
                self._record_event(
                    database,
                    run,
                    "run.failed",
                    {
                        "run_id": str(run.id),
                        "error_class": type(exc).__name__,
                    },
                )
                return
            self._transition_run(database, run, RUN_COMPLETED)
            # Assign after the transition: _transition_run expires the ORM
            # instance and would otherwise discard this change.
            run.result = synth_task.output_payload
            self._record_event(
                database, run, "run.completed", {"run_id": str(run.id)}
            )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _run_planner(
        self,
        database: OrmSession,
        run: Run,
        task: AgentTask,
    ) -> None:
        plan = self.planner.plan(task.input_payload or {})
        task.output_payload = {"plan": plan}
        task.status = TASK_SUCCEEDED
        self._record_event(
            database,
            run,
            "task.succeeded",
            {
                "run_id": str(run.id),
                "stage_index": 0,
                "task_role": "planner",
            },
        )

    def _run_stage_worker(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
        task: AgentTask,
    ) -> None:
        output = self.worker.work(task.input_payload or {})
        payload = {
            "run_id": str(run.id),
            "stage_index": stage.stage_index,
            **output,
        }
        self.blackboard.write_entry_on_session(
            database,
            self._identity_of(run),
            run_id=run.id,
            stage_id=stage.id,
            task_id=task.id,
            namespace=stage.name,
            author=f"fake-worker:{stage.name}",
            payload=payload,
            key=task.idempotency_key,
        )
        task.output_payload = output
        task.status = TASK_SUCCEEDED
        self._record_event(
            database,
            run,
            "task.succeeded",
            {
                "run_id": str(run.id),
                "stage_index": stage.stage_index,
                "task_role": "worker",
            },
        )

    def _run_stage_judge(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
        task: AgentTask,
    ) -> None:
        entries = self._stage_entries(database, run, stage)
        verdict = self.judge.judge(
            [
                {
                    "namespace": entry.namespace,
                    "version": entry.version,
                    "author": entry.author,
                    "content_hash": entry.content_hash,
                    "payload": entry.payload,
                }
                for entry in entries
            ]
        )
        existing = database.scalar(
            select(Review).where(
                Review.run_id == run.id,
                Review.idempotency_key == task.idempotency_key,
            )
        )
        if existing is None:
            database.add(
                Review(
                    tenant_id=run.tenant_id,
                    user_id=run.user_id,
                    run_id=run.id,
                    stage_id=stage.id,
                    judge="fake-judge",
                    verdict=verdict.verdict,
                    reason=verdict.reason,
                    idempotency_key=task.idempotency_key,
                )
            )
            database.flush()
        task.output_payload = {
            "verdict": verdict.verdict,
            "reason": verdict.reason,
        }
        task.status = TASK_SUCCEEDED

    def _run_synthesizer(
        self,
        database: OrmSession,
        run: Run,
        task: AgentTask,
    ) -> None:
        snapshot = self._approved_snapshot_dicts(database, run)
        result = self.synthesizer.synthesize(snapshot)
        task.output_payload = result
        task.status = TASK_SUCCEEDED
        self._record_event(
            database,
            run,
            "task.succeeded",
            {
                "run_id": str(run.id),
                "stage_index": run.stage_index,
                "task_role": "synthesizer",
            },
        )

    def _apply_verdict(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
        review: Review,
    ) -> None:
        if review.verdict == VERDICT_APPROVED:
            database.execute(
                update(BlackboardEntry)
                .where(
                    BlackboardEntry.run_id == run.id,
                    BlackboardEntry.stage_id == stage.id,
                    BlackboardEntry.approval_status == APPROVAL_PENDING,
                )
                .values(approval_status=APPROVAL_APPROVED)
            )
            self._mark_stage_approved(database, stage)
            self._record_event(
                database,
                run,
                "judgment.approved",
                {"run_id": str(run.id), "stage_index": stage.stage_index},
            )
            self._record_event(
                database,
                run,
                "stage.approved",
                {"run_id": str(run.id), "stage_index": stage.stage_index},
            )
            next_stage = self._stage_by_index(database, run, stage.stage_index + 1)
            if next_stage is not None:
                self._transition_run(database, run, RUN_STAGE_RUNNING)
                run.stage_index = next_stage.stage_index
                self._stage_started(database, run, next_stage)
            else:
                self._transition_run(database, run, RUN_SYNTHESIZING)
                self._record_event(
                    database,
                    run,
                    "run.synthesizing",
                    {"run_id": str(run.id)},
                )
            return
        if review.verdict == VERDICT_REJECTED:
            database.execute(
                update(BlackboardEntry)
                .where(
                    BlackboardEntry.run_id == run.id,
                    BlackboardEntry.stage_id == stage.id,
                    BlackboardEntry.approval_status == APPROVAL_PENDING,
                )
                .values(approval_status=APPROVAL_REJECTED)
            )
            self._mark_stage_rejected(database, stage)
            self._record_event(
                database,
                run,
                "judgment.rejected",
                {
                    "run_id": str(run.id),
                    "stage_index": stage.stage_index,
                    "reason_class": "rejected",
                },
            )
            self._record_event(
                database,
                run,
                "stage.rejected",
                {"run_id": str(run.id), "stage_index": stage.stage_index},
            )
            self._transition_run(database, run, RUN_AWAITING_USER)
            self._record_event(
                database,
                run,
                "run.awaiting_user",
                {"run_id": str(run.id), "stage_index": stage.stage_index},
            )

    def _ensure_plan_stages(
        self, database: OrmSession, run: Run, plan: list[str]
    ) -> None:
        for index, name in enumerate(plan, start=1):
            existing = self._stage_by_index(database, run, index)
            if existing is not None:
                continue
            database.add(
                Stage(
                    tenant_id=run.tenant_id,
                    user_id=run.user_id,
                    run_id=run.id,
                    stage_index=index,
                    name=name,
                    status=STAGE_PENDING,
                    version=0,
                )
            )
        database.flush()

    def _ensure_task(
        self,
        database: OrmSession,
        run: Run,
        *,
        stage_id: UUID | None,
        role: str,
        key: str,
        input_payload: dict,
    ) -> AgentTask:
        existing = database.scalar(
            select(AgentTask).where(
                AgentTask.run_id == run.id,
                AgentTask.idempotency_key == key,
            )
        )
        if existing is not None:
            return existing
        task = AgentTask(
            tenant_id=run.tenant_id,
            user_id=run.user_id,
            run_id=run.id,
            stage_id=stage_id,
            role=role,
            status=TASK_QUEUED,
            idempotency_key=key,
            input_payload=input_payload,
            version=0,
        )
        database.add(task)
        database.flush()
        return task

    def _claim_and_execute(
        self,
        database: OrmSession,
        run: Run,
        task: AgentTask,
        *,
        execute,
    ) -> None:
        """Claim the queued/failed task with a conditional update. Zero rows
        means a duplicate executor already claimed it — skip execution."""
        claimed = database.execute(
            update(AgentTask)
            .where(
                AgentTask.id == task.id,
                AgentTask.status.in_((TASK_QUEUED, TASK_FAILED)),
            )
            .values(status=TASK_RUNNING, version=AgentTask.version + 1)
        )
        if claimed.rowcount != 1:
            return
        task.status = TASK_RUNNING
        database.flush()
        try:
            execute(task)
            database.flush()
        except Exception:
            self._mark_task_failed(database, task)
            raise

    def _mark_task_failed(
        self, database: OrmSession, task: AgentTask
    ) -> None:
        database.execute(
            update(AgentTask)
            .where(AgentTask.id == task.id)
            .values(status=TASK_FAILED, version=AgentTask.version + 1)
        )
        task.status = TASK_FAILED

    def _mark_stage_retrying(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
        exc: Exception,
    ) -> None:
        database.execute(
            update(Stage)
            .where(Stage.id == stage.id)
            .values(status=STAGE_RETRYING, version=Stage.version + 1)
        )
        stage.status = STAGE_RETRYING
        self._record_event(
            database,
            run,
            "stage.retrying",
            {
                "run_id": str(run.id),
                "stage_index": stage.stage_index,
                "error_class": type(exc).__name__,
            },
        )
        if run.status in (RUN_STAGE_RUNNING, RUN_JUDGING):
            self._transition_run(database, run, RUN_RETRYING)

    def _mark_stage_judging(self, database: OrmSession, stage: Stage) -> None:
        database.execute(
            update(Stage)
            .where(Stage.id == stage.id)
            .values(status=STAGE_JUDGING, version=Stage.version + 1)
        )
        stage.status = STAGE_JUDGING

    def _mark_stage_approved(self, database: OrmSession, stage: Stage) -> None:
        database.execute(
            update(Stage)
            .where(Stage.id == stage.id)
            .values(status=STAGE_APPROVED, version=Stage.version + 1)
        )
        stage.status = STAGE_APPROVED

    def _mark_stage_rejected(self, database: OrmSession, stage: Stage) -> None:
        database.execute(
            update(Stage)
            .where(Stage.id == stage.id)
            .values(status=STAGE_REJECTED, version=Stage.version + 1)
        )
        stage.status = STAGE_REJECTED

    def _stage_started(self, database: OrmSession, run: Run, stage: Stage) -> None:
        stage.status = STAGE_RUNNING
        self._record_event(
            database,
            run,
            "stage.running",
            {
                "run_id": str(run.id),
                "stage_index": stage.stage_index,
                "stage_name": stage.name,
            },
        )

    def _transition_run(
        self, database: OrmSession, run: Run, following: str
    ) -> None:
        assert_legal_transition(run.status, following)
        result = database.execute(
            update(Run)
            .where(Run.id == run.id, Run.version == run.version)
            .values(
                status=following,
                version=Run.version + 1,
                updated_at=datetime.now(UTC),
            )
        )
        if result.rowcount != 1:
            raise OptimisticLockError(
                f"Run {run.id} version conflict while transitioning "
                f"{run.status} -> {following}"
            )
        # Drop the ORM object's dirty state so the commit does not flush a
        # second (stale) UPDATE; the next attribute access reloads the row.
        database.expire(run)

    def _mark_queued_tasks_cancelled(
        self, database: OrmSession, run_id: UUID
    ) -> None:
        database.execute(
            update(AgentTask)
            .where(
                AgentTask.run_id == run_id,
                AgentTask.status == TASK_QUEUED,
            )
            .values(status=TASK_CANCELLED, version=AgentTask.version + 1)
        )

    def _record_event(
        self,
        database: OrmSession,
        run: Run,
        event_type: str,
        payload: dict,
    ) -> None:
        sequence = (
            database.scalar(
                select(func.coalesce(func.max(RunEvent.sequence), 0)).where(
                    RunEvent.run_id == run.id
                )
            )
            or 0
        ) + 1
        database.add(
            RunEvent(
                tenant_id=run.tenant_id,
                user_id=run.user_id,
                run_id=run.id,
                sequence=sequence,
                event_type=event_type,
                payload=payload,
            )
        )

    # --- lookups ------------------------------------------------------
    @staticmethod
    def _lock_run(database: OrmSession, run_id: UUID) -> Run:
        run = database.scalar(
            select(Run).where(Run.id == run_id).with_for_update()
        )
        if run is None:
            raise RunNotFoundError
        return run

    @staticmethod
    def _current_stage(database: OrmSession, run: Run) -> Stage | None:
        return OrchestrationService._stage_by_index(database, run, run.stage_index)

    @staticmethod
    def _stage_by_index(
        database: OrmSession, run: Run, stage_index: int
    ) -> Stage | None:
        return database.scalar(
            select(Stage).where(
                Stage.run_id == run.id,
                Stage.stage_index == stage_index,
            )
        )

    def _stage_entries(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
    ) -> list[BlackboardEntry]:
        return list(
            database.scalars(
                select(BlackboardEntry).where(
                    BlackboardEntry.run_id == run.id,
                    BlackboardEntry.stage_id == stage.id,
                )
            )
        )

    def _snapshot_payloads(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
    ) -> list[dict]:
        rows = self.blackboard.read_approved_snapshot_on_session(
            database,
            self._identity_of(run),
            run_id=run.id,
            before_stage_index=stage.stage_index,
        )
        return [
            {"namespace": row.namespace, "version": row.version, "payload": row.payload}
            for row in rows
        ]

    def _approved_snapshot_dicts(
        self,
        database: OrmSession,
        run: Run,
    ) -> list[dict]:
        rows = self.blackboard.read_approved_snapshot_on_session(
            database,
            self._identity_of(run),
            run_id=run.id,
            before_stage_index=10**6,
        )
        return [
            {
                "namespace": row.namespace,
                "version": row.version,
                "author": row.author,
                "content_hash": row.content_hash,
                "payload": row.payload,
            }
            for row in rows
        ]

    def _review_for_stage(
        self,
        database: OrmSession,
        run: Run,
        stage: Stage,
    ) -> Review | None:
        return database.scalar(
            select(Review).where(
                Review.run_id == run.id,
                Review.stage_id == stage.id,
            )
        )

    @staticmethod
    def _identity_of(run: Run) -> UserIdentity:
        return UserIdentity(
            id=run.user_id,
            tenant_id=run.tenant_id,
            email="",
            display_name=None,
        )
