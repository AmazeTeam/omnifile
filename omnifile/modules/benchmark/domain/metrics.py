"""Retrieval metrics (pure functions, BEIR-style).

Binary relevance is derived upstream from the human labels (label >= relevant).
Everything here operates on an ordered list of booleans (rank 1 first), so it is
trivially unit-testable and reused unchanged by any dataset (including public
BEIR-style datasets whose qrels populate the same judgments).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence


@dataclass
class QueryEval:
    """Per-query evaluation input, prepared by the EvaluationService.

    ``relevances`` is ordered by retrieval rank (index 0 == rank 1). ``num_judged``
    is how many of the returned results carry a human label -- a query with zero
    judged results is excluded from the aggregate so unjudged queries don't drag
    the score to zero.
    """

    query_id: str
    category: str  # breakdown bucket: "text" | "image" | "hybrid"
    relevances: list[bool] = field(default_factory=list)
    num_results: int = 0
    num_judged: int = 0


def precision_at_k(relevances: Sequence[bool], k: int) -> float:
    """Fraction of the top-k results that are relevant (divided by k, BEIR-style:
    returning fewer than k results is not rewarded)."""
    if k <= 0:
        return 0.0
    top = relevances[:k]
    return sum(1 for r in top if r) / k


def hit_rate_at_k(relevances: Sequence[bool], k: int) -> float:
    """1.0 if any of the top-k results is relevant, else 0.0 (a.k.a. Success@k)."""
    if k <= 0:
        return 0.0
    return 1.0 if any(relevances[:k]) else 0.0


def reciprocal_rank(relevances: Sequence[bool]) -> float:
    """1 / rank of the first relevant result; 0 if none is relevant."""
    for index, relevant in enumerate(relevances, start=1):
        if relevant:
            return 1.0 / index
    return 0.0


def _mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def _block(evals: Sequence[QueryEval], k_values: Sequence[int]) -> dict:
    """Compute the metric block (P@k, HitRate@k, MRR) over a set of queries."""
    return {
        "num_queries": len(evals),
        "precision_at_k": {
            str(k): _mean(precision_at_k(e.relevances, k) for e in evals) for k in k_values
        },
        "hit_rate_at_k": {
            str(k): _mean(hit_rate_at_k(e.relevances, k) for e in evals) for k in k_values
        },
        "mrr": _mean(reciprocal_rank(e.relevances) for e in evals),
    }


# The breakdown buckets reported, in display order.
_BUCKETS = ("text", "image", "hybrid")


def aggregate(evals: Sequence[QueryEval], k_values: Sequence[int]) -> dict:
    """Aggregate per-query evals into overall + per-category metrics.

    Only queries with at least one judged result contribute. ``overall.score``
    is the headline benchmark score (mean MRR across judged queries).
    """
    judged = [e for e in evals if e.num_judged > 0]

    overall = _block(judged, k_values)
    overall["score"] = overall["mrr"]

    breakdown = {bucket: _block([e for e in judged if e.category == bucket], k_values)
                 for bucket in _BUCKETS}

    return {
        "k_values": list(k_values),
        "overall": overall,
        "breakdown": breakdown,
        "coverage": {
            "total_queries": len(evals),
            "judged_queries": len(judged),
            "unjudged_queries": len(evals) - len(judged),
        },
    }
