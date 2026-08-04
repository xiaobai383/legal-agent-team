"""Milestone 5 orchestration contract tests (no database required).

These tests lock in the state machine, blackboard hashing rules, fake
component determinism and the public API contract before any implementation
exists. They run in the ordinary unit-test pass.
"""

import pytest

from app.main import create_app


def test_run_state_machine_accepts_the_milestone_chain():
    from app.orchestrator.state_machine import (
        LEGAL_RUN_TRANSITIONS,
        assert_legal_transition,
    )

    chain = [
        "QUEUED",
        "PLANNING",
        "STAGE_RUNNING",
        "JUDGING",
        "SYNTHESIZING",
        "COMPLETED",
    ]
    for current, following in zip(chain, chain[1:]):
        assert_legal_transition(current, following)
        assert following in LEGAL_RUN_TRANSITIONS[current]


def test_run_state_machine_rejects_illegal_transitions():
    from app.orchestrator.state_machine import (
        IllegalTransitionError,
        assert_legal_transition,
    )

    for current, following in [
        ("QUEUED", "COMPLETED"),
        ("QUEUED", "STAGE_RUNNING"),
        ("PLANNING", "SYNTHESIZING"),
        ("STAGE_RUNNING", "COMPLETED"),
        ("SYNTHESIZING", "PLANNING"),
        ("COMPLETED", "PLANNING"),
    ]:
        with pytest.raises(IllegalTransitionError):
            assert_legal_transition(current, following)


def test_run_state_machine_judgment_barrier_routes():
    from app.orchestrator.state_machine import (
        LEGAL_RUN_TRANSITIONS,
        assert_legal_transition,
    )

    assert_legal_transition("JUDGING", "PAUSED")
    assert_legal_transition("JUDGING", "RETRYING")
    assert_legal_transition("JUDGING", "AWAITING_USER")
    assert_legal_transition("JUDGING", "FAILED")
    assert_legal_transition("PAUSED", "STAGE_RUNNING")
    assert_legal_transition("RETRYING", "STAGE_RUNNING")
    # A run that is waiting on a user decision cannot silently resume stages.
    assert "STAGE_RUNNING" not in LEGAL_RUN_TRANSITIONS["AWAITING_USER"]


def test_run_state_machine_terminal_statuses_are_sinks():
    from app.orchestrator.state_machine import (
        IllegalTransitionError,
        TERMINAL_RUN_STATUSES,
        assert_legal_transition,
    )

    assert TERMINAL_RUN_STATUSES == {
        "COMPLETED",
        "AWAITING_USER",
        "FAILED",
        "CANCELLED",
    }
    for terminal in TERMINAL_RUN_STATUSES:
        with pytest.raises(IllegalTransitionError):
            assert_legal_transition(terminal, "PLANNING")


def test_blackboard_content_hash_is_deterministic_and_key_order_insensitive():
    from app.orchestrator.blackboard import content_hash

    first = content_hash({"a": 1, "b": [1, 2], "c": {"nested": True}})
    second = content_hash({"c": {"nested": True}, "b": [1, 2], "a": 1})
    assert first == second
    assert len(first) == 64
    assert first != content_hash({"a": 2, "b": [1, 2], "c": {"nested": True}})


def test_blackboard_idempotency_key_is_scoped_and_stable():
    from app.orchestrator.blackboard import idempotency_key

    key = idempotency_key("run-1", "stage-1", "worker")
    assert key == idempotency_key("run-1", "stage-1", "worker")
    assert key != idempotency_key("run-1", "stage-2", "worker")
    assert key != idempotency_key("run-2", "stage-1", "worker")


def test_fake_planner_returns_fixed_stage_plan():
    from app.orchestrator.fakes import FakePlanner

    planner = FakePlanner()
    first = planner.plan({"case_type": "contract", "parties": ["A", "B"]})
    second = planner.plan({"case_type": "contract", "parties": ["A", "B"]})
    assert first == second
    assert isinstance(first, list) and len(first) >= 2
    assert first == ["research", "analysis", "strategy"]


def test_fake_worker_is_deterministic_for_fixed_input():
    from app.orchestrator.fakes import FakeWorker

    worker = FakeWorker()
    payload = {"stage": "research", "request": {"case_type": "contract"}}
    assert worker.work(payload) == worker.work(payload)
    assert "summary" in worker.work(payload)


def test_fake_judge_verdicts_cover_approve_reject_and_failure():
    from app.orchestrator.fakes import FakeJudge

    judge = FakeJudge()
    assert judge.judge([]).verdict == "approved"
    assert judge.judge([{"payload": {"note": "ok"}}]).verdict == "approved"
    assert judge.judge([{"payload": {"reject": True}}]).verdict == "rejected"
    with pytest.raises(RuntimeError):
        judge.judge([{"payload": {"judge_fail": True}}])


def test_fake_synthesizer_consumes_approved_snapshot():
    from app.orchestrator.fakes import FakeSynthesizer

    synthesizer = FakeSynthesizer()
    result = synthesizer.synthesize(
        [{"namespace": "research", "payload": {"k": "v"}}]
    )
    assert isinstance(result, dict)
    assert "conclusion" in result


def test_orchestrator_routes_exist_in_openapi_with_auth_contract():
    schema = create_app().openapi()
    paths = schema["paths"]
    assert {
        "/api/v1/runs",
        "/api/v1/runs/{run_id}",
        "/api/v1/runs/{run_id}/events",
        "/api/v1/runs/{run_id}/cancel",
    } <= set(paths)

    assert paths["/api/v1/runs"]["post"]["security"] == [
        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
    ]
    assert paths["/api/v1/runs/{run_id}"]["get"]["security"] == [
        {"AccessCookie": []}
    ]
    assert paths["/api/v1/runs/{run_id}/events"]["get"]["security"] == [
        {"AccessCookie": []}
    ]
    assert paths["/api/v1/runs/{run_id}/cancel"]["post"]["security"] == [
        {"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}
    ]


def test_run_trigger_route_is_disabled_by_default():
    from fastapi.testclient import TestClient

    client = TestClient(create_app())
    response = client.post(
        "/api/v1/runs",
        json={"session_id": None, "request": {"case_type": "contract"}},
    )
    assert response.status_code == 403


def test_orchestrator_models_declare_milestone_columns():
    from app.db.models.orchestrator import (
        AgentTask,
        BlackboardEntry,
        Review,
        Run,
        RunEvent,
        Stage,
    )

    blackboard_columns = {column.name for column in BlackboardEntry.__table__.columns}
    assert {
        "run_id",
        "stage_id",
        "task_id",
        "namespace",
        "version",
        "author",
        "content_hash",
        "approval_status",
        "tenant_id",
        "user_id",
        "idempotency_key",
    } <= blackboard_columns

    run_columns = {column.name for column in Run.__table__.columns}
    assert {"status", "stage_index", "version", "request"} <= run_columns

    task_columns = {column.name for column in AgentTask.__table__.columns}
    assert {"role", "status", "idempotency_key"} <= task_columns

    review_columns = {column.name for column in Review.__table__.columns}
    assert {"verdict", "judge", "reason"} <= review_columns

    event_columns = {column.name for column in RunEvent.__table__.columns}
    assert {"sequence", "event_type", "payload"} <= event_columns

    stage_columns = {column.name for column in Stage.__table__.columns}
    assert {"stage_index", "name", "status", "version"} <= stage_columns


def test_orchestrator_models_registered_in_aggregate_exports():
    import app.db.models as models

    for name in ("Run", "Stage", "AgentTask", "BlackboardEntry", "Review", "RunEvent"):
        assert getattr(models, name) is not None
