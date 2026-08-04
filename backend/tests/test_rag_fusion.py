"""Unit tests for RRF fusion and expiry downweighting (milestone 4)."""

from datetime import date

import pytest

from app.rag.fusion import (
    ExpiredLawPolicy,
    apply_expiry_policy,
    fuse_rrf,
    rerank_and_select,
)


def test_fuse_rrf_prefers_documents_ranked_high_in_both_lists():
    dense_ranking = ["a", "b", "c", "d"]
    sparse_ranking = ["b", "a", "e", "f"]
    fused = fuse_rrf(dense_ranking, sparse_ranking, k=60)
    assert fused[0] in ("a", "b")
    assert set(fused) == {"a", "b", "c", "d", "e", "f"}
    assert fused.index("b") < fused.index("e")


def test_fuse_rrf_single_list_is_identity():
    fused = fuse_rrf(["x", "y", "z"], [], k=60)
    assert fused == ["x", "y", "z"]


def test_fuse_rrf_respects_k_constant():
    # With a small k, a top-1 single-list hit beats a far-rank hit in both
    # lists; with a large k the ranks flatten and multi-list presence wins.
    dense = ["a"] + [f"d{index}" for index in range(49)] + ["b"]
    sparse = [f"s{index}" for index in range(49)] + ["b"]
    low_k = fuse_rrf(dense, sparse, k=1)
    high_k = fuse_rrf(dense, sparse, k=60)
    assert low_k[0] == "a"
    assert high_k[0] == "b"


def test_rerank_and_select_orders_by_rerank_score_descending():
    scores = {"b": 0.9, "a": 0.5, "c": 0.7}
    selected = rerank_and_select(scores, limit=2)
    assert selected == ["b", "c"]


def test_apply_expiry_policy_marks_and_downweights_expired_laws():
    today = date(2026, 8, 3)
    active = ExpiredLawPolicy(
        status="active",
        multiplier=1.0,
        effective_date=None,
        expiry_date=None,
    )
    expired = ExpiredLawPolicy(
        status="expired",
        multiplier=0.3,
        effective_date=date(2010, 1, 1),
        expiry_date=date(2020, 1, 1),
    )
    downgraded_active, reason_active = apply_expiry_policy(active, 0.8, today)
    downgraded_expired, reason_expired = apply_expiry_policy(expired, 0.8, today)
    assert downgraded_active == 0.8
    assert reason_active is None
    assert downgraded_expired == pytest.approx(0.24)
    assert reason_expired == "expired"


def test_apply_expiry_policy_treats_today_as_active():
    today = date(2026, 8, 3)
    expires_today = ExpiredLawPolicy(
        status="active",
        multiplier=1.0,
        effective_date=None,
        expiry_date=today,
    )
    score, reason = apply_expiry_policy(expires_today, 0.8, today)
    assert score == 0.8
    assert reason is None
