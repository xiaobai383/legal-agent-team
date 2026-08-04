"""Shared blackboard: content hashing, idempotency keys and the write/read
service backed by database transactions.

Concurrency model (milestone 5):
- All writes for one run serialize on the run row (``SELECT ... FOR UPDATE``),
  which is how the per-namespace ``version`` is minted without a global
  singleton or thread lock.
- Every blackboard write carries a stable idempotency key; a duplicate
  delivery resolves to the already-written entry and never writes twice.
- Readers only see entries that are either (a) approved and belong to an
  earlier stage, or (b) written by their own task. Same-stage peers' unjudged
  results are invisible, so tasks cannot copy each other's un-judged output.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.auth.service import UserIdentity
from app.db.models.orchestrator import BlackboardEntry, Run, Stage
from app.db.session import database_transaction
from app.orchestrator.state_machine import APPROVAL_APPROVED, APPROVAL_PENDING

NAMESPACE_PLAN: str = "plan"


def content_hash(payload: dict) -> str:
    """Stable, key-order-insensitive SHA-256 hex digest of a payload."""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def idempotency_key(run_id: str, stage_key: str, role: str) -> str:
    """Stable key: re-delivering the same unit of work cannot write twice."""
    return f"run:{run_id}:{stage_key}:{role}"


class BlackboardNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class BlackboardSnapshotEntry:
    namespace: str
    version: int
    author: str
    payload: dict
    content_hash: str


class BlackboardService:
    def __init__(self, session_factory: sessionmaker[OrmSession]) -> None:
        self.session_factory = session_factory

    def write_entry(
        self,
        identity: UserIdentity,
        *,
        run_id: UUID,
        stage_id: UUID,
        task_id: UUID,
        namespace: str,
        author: str,
        payload: dict,
        key: str,
    ) -> BlackboardEntry:
        """Persist one blackboard entry exactly once per idempotency key."""
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            database.scalar(
                select(Run).where(Run.id == run_id).with_for_update()
            )
            return self.write_entry_on_session(
                database,
                identity,
                run_id=run_id,
                stage_id=stage_id,
                task_id=task_id,
                namespace=namespace,
                author=author,
                payload=payload,
                key=key,
            )

    def write_entry_on_session(
        self,
        database: OrmSession,
        identity: UserIdentity,
        *,
        run_id: UUID,
        stage_id: UUID,
        task_id: UUID,
        namespace: str,
        author: str,
        payload: dict,
        key: str,
    ) -> BlackboardEntry:
        """Idempotent write inside an existing transaction. The caller is
        expected to hold the run row lock, so writers of one run serialize."""
        digest = content_hash(payload)
        existing = database.scalar(
            select(BlackboardEntry).where(
                BlackboardEntry.run_id == run_id,
                BlackboardEntry.idempotency_key == key,
            )
        )
        if existing is not None:
            database.expunge(existing)
            return existing
        version = (
            database.scalar(
                select(func.coalesce(func.max(BlackboardEntry.version), 0)).where(
                    BlackboardEntry.run_id == run_id,
                    BlackboardEntry.namespace == namespace,
                )
            )
            or 0
        ) + 1
        entry = BlackboardEntry(
            tenant_id=identity.tenant_id,
            user_id=identity.id,
            run_id=run_id,
            stage_id=stage_id,
            task_id=task_id,
            namespace=namespace,
            version=version,
            author=author,
            content_hash=digest,
            approval_status=APPROVAL_PENDING,
            idempotency_key=key,
            payload=payload,
        )
        database.add(entry)
        database.flush()
        database.expunge(entry)
        return entry

    def read_approved_snapshot(
        self,
        identity: UserIdentity,
        *,
        run_id: UUID,
        before_stage_index: int,
    ) -> list[BlackboardSnapshotEntry]:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            return self.read_approved_snapshot_on_session(
                database,
                identity,
                run_id=run_id,
                before_stage_index=before_stage_index,
            )

    def read_approved_snapshot_on_session(
        self,
        database: OrmSession,
        identity: UserIdentity,
        *,
        run_id: UUID,
        before_stage_index: int,
    ) -> list[BlackboardSnapshotEntry]:
        """Approved entries from stages strictly before the given index."""
        rows = list(
            database.scalars(
                select(BlackboardEntry)
                .join(Stage, Stage.id == BlackboardEntry.stage_id)
                .where(
                    BlackboardEntry.run_id == run_id,
                    BlackboardEntry.approval_status == APPROVAL_APPROVED,
                    Stage.stage_index < before_stage_index,
                )
                .order_by(
                    BlackboardEntry.namespace.asc(),
                    BlackboardEntry.version.asc(),
                )
            )
        )
        return [
            BlackboardSnapshotEntry(
                namespace=row.namespace,
                version=row.version,
                author=row.author,
                payload=row.payload,
                content_hash=row.content_hash,
            )
            for row in rows
        ]

    def read_task_entries(
        self,
        identity: UserIdentity,
        *,
        run_id: UUID,
        task_id: UUID,
    ) -> list[BlackboardEntry]:
        """Entries written by one task (own output, any approval state)."""
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            rows = list(
                database.scalars(
                    select(BlackboardEntry).where(
                        BlackboardEntry.run_id == run_id,
                        BlackboardEntry.task_id == task_id,
                    )
                )
            )
            for row in rows:
                database.expunge(row)
            return rows

    def count_entries(
        self,
        identity: UserIdentity,
        *,
        run_id: UUID,
    ) -> int:
        with database_transaction(
            self.session_factory, identity.tenant_id, identity.id
        ) as database:
            return (
                database.scalar(
                    select(func.count(BlackboardEntry.id)).where(
                        BlackboardEntry.run_id == run_id
                    )
                )
                or 0
            )
