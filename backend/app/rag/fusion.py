"""Reciprocal rank fusion, rerank selection and expiry downweighting."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Sequence


def fuse_rrf(
    dense_ranking: Sequence[str],
    sparse_ranking: Sequence[str],
    *,
    k: int = 60,
) -> list[str]:
    """Fuse two ranked id lists with reciprocal rank fusion (RRF)."""
    scores: dict[str, float] = {}
    for position, identifier in enumerate(dense_ranking, start=1):
        scores[identifier] = scores.get(identifier, 0.0) + 1.0 / (k + position)
    for position, identifier in enumerate(sparse_ranking, start=1):
        scores[identifier] = scores.get(identifier, 0.0) + 1.0 / (k + position)
    return sorted(scores, key=scores.get, reverse=True)  # type: ignore[arg-type]


def rerank_and_select(
    scores: Mapping[str, float],
    *,
    limit: int,
) -> list[str]:
    return sorted(scores, key=scores.get, reverse=True)[:limit]  # type: ignore[arg-type]


@dataclass(frozen=True)
class ExpiredLawPolicy:
    status: str
    multiplier: float
    effective_date: date | None
    expiry_date: date | None


def apply_expiry_policy(
    policy: ExpiredLawPolicy,
    score: float,
    today: date,
) -> tuple[float, str | None]:
    """Downweight expired laws; treat an expiry on today as still active."""
    if policy.expiry_date is not None and policy.expiry_date < today:
        return score * policy.multiplier, "expired"
    return score, None
