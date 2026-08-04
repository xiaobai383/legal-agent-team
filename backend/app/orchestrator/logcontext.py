"""Task logging context with trace_id/run_id/task_id fields (milestone 5).

Every worker log record carries the three correlation fields. ``trace_id``
is a placeholder for later milestones (real distributed tracing); ``run_id``
and ``task_id`` are populated from the current orchestration context. No
payload or sensitive content is ever logged.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Iterator

import logging

_CURRENT: contextvars.ContextVar[dict[str, str]] = contextvars.ContextVar(
    "orchestrator_log_context", default={}
)


class OrchestrationLogFilter(logging.Filter):
    """Attaches trace_id/run_id/task_id to every record it sees."""

    def filter(self, record: logging.LogRecord) -> bool:
        context = _CURRENT.get()
        record.trace_id = context.get("trace_id", "-")
        record.run_id = context.get("run_id", "-")
        record.task_id = context.get("task_id", "-")
        return True


_FILTER = OrchestrationLogFilter()
_filtered_loggers: set[str] = set()


def get_task_logger(name: str) -> logging.Logger:
    """Logger guaranteed to carry the trace/run/task fields on every record."""
    logger = logging.getLogger(name)
    if name not in _filtered_loggers:
        logger.addFilter(_FILTER)
        _filtered_loggers.add(name)
    return logger


@contextmanager
def bind_orchestration_context(
    *, run_id: str, task_id: str = "-", trace_id: str = "-"
) -> Iterator[None]:
    token = _CURRENT.set(
        {"run_id": run_id, "task_id": task_id, "trace_id": trace_id}
    )
    try:
        yield
    finally:
        _CURRENT.reset(token)
