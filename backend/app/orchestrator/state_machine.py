"""Run/Stage/Task state machines (milestone 5).

The transitions are hard-coded: no transition outside this table is ever
accepted, which is what makes the judgment barrier enforceable — the only
paths into ``STAGE_RUNNING`` (creating next-stage work) come from an
approved judgment or an explicit retry.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

# --- Run statuses ---------------------------------------------------------
RUN_QUEUED: Final[str] = "QUEUED"
RUN_PLANNING: Final[str] = "PLANNING"
RUN_STAGE_RUNNING: Final[str] = "STAGE_RUNNING"
RUN_JUDGING: Final[str] = "JUDGING"
RUN_PAUSED: Final[str] = "PAUSED"
RUN_RETRYING: Final[str] = "RETRYING"
RUN_SYNTHESIZING: Final[str] = "SYNTHESIZING"
RUN_COMPLETED: Final[str] = "COMPLETED"
RUN_AWAITING_USER: Final[str] = "AWAITING_USER"
RUN_FAILED: Final[str] = "FAILED"
RUN_CANCELLED: Final[str] = "CANCELLED"

ALL_RUN_STATUSES: Final[frozenset[str]] = frozenset(
    {
        RUN_QUEUED,
        RUN_PLANNING,
        RUN_STAGE_RUNNING,
        RUN_JUDGING,
        RUN_PAUSED,
        RUN_RETRYING,
        RUN_SYNTHESIZING,
        RUN_COMPLETED,
        RUN_AWAITING_USER,
        RUN_FAILED,
        RUN_CANCELLED,
    }
)

TERMINAL_RUN_STATUSES: Final[frozenset[str]] = frozenset(
    {RUN_COMPLETED, RUN_AWAITING_USER, RUN_FAILED, RUN_CANCELLED}
)

# The milestone chain: QUEUED -> PLANNING -> STAGE_RUNNING -> JUDGING ->
# PAUSED/RETRYING -> SYNTHESIZING -> COMPLETED. Terminal: AWAITING_USER /
# FAILED / CANCELLED.
LEGAL_RUN_TRANSITIONS: Final[Mapping[str, frozenset[str]]] = {
    RUN_QUEUED: frozenset({RUN_PLANNING, RUN_CANCELLED, RUN_FAILED}),
    RUN_PLANNING: frozenset(
        {RUN_STAGE_RUNNING, RUN_CANCELLED, RUN_FAILED}
    ),
    RUN_STAGE_RUNNING: frozenset(
        {RUN_JUDGING, RUN_RETRYING, RUN_CANCELLED, RUN_FAILED}
    ),
    RUN_JUDGING: frozenset(
        {
            RUN_STAGE_RUNNING,  # approved, more stages remain
            RUN_SYNTHESIZING,  # approved, last stage
            RUN_PAUSED,  # judge raised a retryable error
            RUN_RETRYING,  # judge failure, retryable
            RUN_AWAITING_USER,  # judgment rejected: barrier holds
            RUN_FAILED,
            RUN_CANCELLED,
        }
    ),
    RUN_PAUSED: frozenset(
        {RUN_STAGE_RUNNING, RUN_FAILED, RUN_CANCELLED}
    ),
    RUN_RETRYING: frozenset(
        {RUN_STAGE_RUNNING, RUN_FAILED, RUN_CANCELLED}
    ),
    RUN_SYNTHESIZING: frozenset({RUN_COMPLETED, RUN_FAILED, RUN_CANCELLED}),
    RUN_COMPLETED: frozenset(),
    RUN_AWAITING_USER: frozenset(),
    RUN_FAILED: frozenset(),
    RUN_CANCELLED: frozenset(),
}

# --- Stage statuses -------------------------------------------------------
STAGE_PENDING: Final[str] = "pending"
STAGE_RUNNING: Final[str] = "running"
STAGE_JUDGING: Final[str] = "judging"
STAGE_APPROVED: Final[str] = "approved"
STAGE_REJECTED: Final[str] = "rejected"
STAGE_PAUSED: Final[str] = "paused"
STAGE_RETRYING: Final[str] = "retrying"

ALL_STAGE_STATUSES: Final[frozenset[str]] = frozenset(
    {
        STAGE_PENDING,
        STAGE_RUNNING,
        STAGE_JUDGING,
        STAGE_APPROVED,
        STAGE_REJECTED,
        STAGE_PAUSED,
        STAGE_RETRYING,
    }
)

# --- Task statuses --------------------------------------------------------
TASK_QUEUED: Final[str] = "queued"
TASK_RUNNING: Final[str] = "running"
TASK_SUCCEEDED: Final[str] = "succeeded"
TASK_FAILED: Final[str] = "failed"
TASK_CANCELLED: Final[str] = "cancelled"

ALL_TASK_STATUSES: Final[frozenset[str]] = frozenset(
    {TASK_QUEUED, TASK_RUNNING, TASK_SUCCEEDED, TASK_FAILED, TASK_CANCELLED}
)

# --- Blackboard entry approval states -------------------------------------
APPROVAL_PENDING: Final[str] = "pending"
APPROVAL_APPROVED: Final[str] = "approved"
APPROVAL_REJECTED: Final[str] = "rejected"

ALL_APPROVAL_STATUSES: Final[frozenset[str]] = frozenset(
    {APPROVAL_PENDING, APPROVAL_APPROVED, APPROVAL_REJECTED}
)

# --- Review verdicts ------------------------------------------------------
VERDICT_APPROVED: Final[str] = "approved"
VERDICT_REJECTED: Final[str] = "rejected"

ALL_VERDICTS: Final[frozenset[str]] = frozenset(
    {VERDICT_APPROVED, VERDICT_REJECTED}
)


class IllegalTransitionError(Exception):
    """Raised when a status change is not allowed by the state machine."""


def assert_legal_transition(current: str, following: str) -> None:
    """Validate ``current -> following`` against the hard-coded table."""
    allowed = LEGAL_RUN_TRANSITIONS.get(current)
    if allowed is None:
        raise IllegalTransitionError(f"Unknown run status: {current!r}")
    if following not in allowed:
        raise IllegalTransitionError(
            f"Illegal run transition: {current} -> {following}"
        )
