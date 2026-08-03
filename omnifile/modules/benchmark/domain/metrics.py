"""Retrieval metrics (pure functions, BEIR-style).

Binary relevance is derived upstream from the human labels (label >= relevant).
Everything here operates on an ordered list of booleans (rank 1 first), so it is
trivially unit-testable and reused unchanged by any dataset (including public
BEIR-style datasets whose qrels populate the same judgments).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence


@dataclass
class QueryEval:
    """Per-query evaluation input, prepared by the EvaluationService.

    ``relevances`` is ordered by retrieval rank (index 0 == rank 1). ``gains``
    is the same list as graded values (0 / 1 / 2 from Label.gain), used by nDCG;
    the binary metrics use ``relevances``. ``num_judged`` is how many of the
    returned results carry a label -- a query with zero judged results is
    excluded from the aggregate so unjudged queries don't drag the score to zero.
    """

    query_id: str
    category: str  # breakdown bucket: "text" | "image" | "hybrid"
    relevances: list[bool] = field(default_factory=list)
    gains: list[int] = field(default_factory=list)
    num_results: int = 0
    num_judged: int = 0
    # Judging progress (G): how many judgments came from a human vs. were
    # pre-seeded from query generation.
    num_human_judged: int = 0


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


def ndcg_at_k(gains: Sequence[int], k: int) -> float:
    """Normalised discounted cumulative gain over graded relevance.

    Uses the standard log2(rank+1) discount and the linear gain (the label's own
    0/1/2), matching BEIR's convention so numbers are comparable with published
    baselines. The ideal ranking is this query's own judged gains sorted
    descending -- with only the retrieved set judged, that is the best ordering
    achievable over what retrieval actually returned.
    """
    if k <= 0:
        return 0.0
    top = list(gains[:k])
    dcg = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(top, start=1))
    ideal = sorted(gains, reverse=True)[:k]
    idcg = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(ideal, start=1))
    return dcg / idcg if idcg else 0.0


def _mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def _block(evals: Sequence[QueryEval], k_values: Sequence[int]) -> dict:
    """Compute the metric block (nDCG@k, P@k, HitRate@k, MRR) over a set of queries."""
    return {
        "num_queries": len(evals),
        "ndcg_at_k": {
            str(k): _mean(ndcg_at_k(e.gains, k) for e in evals) for k in k_values
        },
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

    # Judging progress (G): enough detail for the UI to show what is done, what
    # is left, and where the numbers are still soft.
    retrieved = sum(e.num_results for e in evals)
    total_judged = sum(e.num_judged for e in evals)
    human_judged = sum(e.num_human_judged for e in evals)
    # A judged query that found nothing relevant is worth surfacing separately:
    # it is a real zero, but a cluster of them usually means the query set (or
    # the corpus) needs attention rather than the retriever being broken.
    no_relevant = sum(1 for e in judged if not any(e.relevances))

    return {
        "k_values": list(k_values),
        "overall": overall,
        "breakdown": breakdown,
        "coverage": {
            "total_queries": len(evals),
            "judged_queries": len(judged),
            "unjudged_queries": len(evals) - len(judged),
            "queries_without_relevant": no_relevant,
            "retrieved_results": retrieved,
            "judged_results": total_judged,
            "human_judged_results": human_judged,
            "auto_judged_results": total_judged - human_judged,
            "judged_fraction": (total_judged / retrieved) if retrieved else 0.0,
        },
    }
