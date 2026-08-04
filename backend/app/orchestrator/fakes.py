"""Fixed-input/output fake components for milestone 5.

No real LLM is ever reached: planner, workers, judges and the synthesizer are
all deterministic. Failures are simulated via failpoints so tests (and the
report's reproduction commands) can drive every path — including worker
crashes and judge failures — without a network.

Failpoints can live in the process-local table (``set_failpoints``) or in a
shared JSON file (``set_failpoints_file``); the file variant is how the real
Celery worker subprocess in the integration harness is steered.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Final

# Process-local failpoint registry: {run_id: set of failpoint names}.
# Recognized failpoints:
#   worker-{stage_index}  — FakeWorker raises for that stage
#   judge-{stage_index}   — FakeJudge raises for that stage
#   judge-any             — FakeJudge raises for any stage
#   planner               — FakePlanner raises
#   synthesize            — FakeSynthesizer raises
FAILPOINTS: Final[dict[str, set[str]]] = {}

DEFAULT_PLAN: Final[tuple[str, ...]] = ("research", "analysis", "strategy")


@dataclass(frozen=True)
class Verdict:
    verdict: str
    reason: str


def _failpoint_file() -> str | None:
    return os.environ.get("LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE") or None


def _has_failpoint(run_id: str, name: str) -> bool:
    if name in FAILPOINTS.get(run_id, set()):
        return True
    path = _failpoint_file()
    if not path:
        return False
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return False
    return name in set(data.get(str(run_id), []))


def set_failpoints(run_id: str, names: set[str]) -> None:
    FAILPOINTS[run_id] = set(names)


def clear_failpoints(run_id: str) -> None:
    FAILPOINTS.pop(run_id, None)


def set_failpoints_file(run_id: str, names: set[str]) -> None:
    """Write failpoints to the shared file read by worker subprocesses."""
    path = _failpoint_file()
    if not path:
        raise RuntimeError("LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE is not set")
    data: dict[str, list[str]] = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    if names:
        data[str(run_id)] = sorted(names)
    else:
        data.pop(str(run_id), None)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def clear_failpoints_file(run_id: str) -> None:
    set_failpoints_file(run_id, set())


class FakePlanner:
    """Fixed plan: research -> analysis -> strategy."""

    def plan(self, request: dict[str, Any]) -> list[str]:
        run_id = str(request.get("run_id", ""))
        if _has_failpoint(run_id, "planner"):
            raise RuntimeError("FakePlanner failure injected by failpoint")
        return list(DEFAULT_PLAN)


class FakeWorker:
    """Deterministic stage worker. Output only depends on the stage name, the
    approved snapshot and the run request — never on hidden state.

    The request can steer the deterministic outcomes: ``reject_stage`` /
    ``judge_fail_stage`` flag one stage for rejection / judge failure, which
    lets tests exercise the judgment barrier without any real LLM.
    """

    def work(self, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = str(payload.get("run_id", ""))
        stage = str(payload.get("stage", ""))
        stage_index = int(payload.get("stage_index", -1))
        if _has_failpoint(run_id, f"worker-{stage_index}"):
            raise RuntimeError(f"FakeWorker failure injected for {stage}")
        request = payload.get("request") or {}
        return {
            "stage": stage,
            "summary": f"Deterministic summary for stage {stage}",
            "key_points": [f"key point 1 for {stage}", f"key point 2 for {stage}"],
            "sources_seen": len(payload.get("approved_snapshot", [])),
            "reject": request.get("reject_stage") == stage,
            "judge_fail": request.get("judge_fail_stage") == stage,
        }


class FakeJudge:
    """Approves everything except explicitly rejected payloads; raises when a
    judge failpoint is armed (simulates a judging outage)."""

    def judge(self, entries: list[dict[str, Any]]) -> Verdict:
        run_ids = {str(e.get("payload", {}).get("run_id", "")) for e in entries}
        run_ids.discard("")
        stage_indices = {
            int(e.get("payload", {}).get("stage_index", -1)) for e in entries
        }
        for run_id in run_ids:
            if _has_failpoint(run_id, "judge-any") or any(
                _has_failpoint(run_id, f"judge-{index}") for index in stage_indices
            ):
                raise RuntimeError("FakeJudge failure injected by failpoint")
        for entry in entries:
            payload = entry.get("payload") or {}
            if payload.get("judge_fail") is True:
                raise RuntimeError("Judge refused to judge failing payload")
        for entry in entries:
            payload = entry.get("payload") or {}
            if payload.get("reject") is True:
                return Verdict(
                    verdict="rejected", reason="FakeJudge: payload flagged for rejection"
                )
        return Verdict(verdict="approved", reason="FakeJudge: deterministic approval")


class FakeSynthesizer:
    """Aggregates the approved snapshot into a final result."""

    def synthesize(self, snapshot: list[dict[str, Any]]) -> dict[str, Any]:
        run_ids = {
            str(e.get("payload", {}).get("run_id", "")) for e in snapshot
        }
        run_ids.discard("")
        for run_id in run_ids:
            if _has_failpoint(run_id, "synthesize"):
                raise RuntimeError("FakeSynthesizer failure injected by failpoint")
        return {
            "conclusion": "Deterministic synthesis of the approved stages",
            "stages_synthesized": len(snapshot),
            "namespaces": sorted({entry.get("namespace", "") for entry in snapshot}),
        }
