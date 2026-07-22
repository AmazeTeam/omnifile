"""Reciprocal Rank Fusion.

Implemented here because langchain's EnsembleRetriever (which provided RRF) was
removed in langchain 1.x and langchain-community is sunset.
"""
from __future__ import annotations

from collections import defaultdict

from omnifile.modules.shared.schemas import RetrievalCandidate

DEFAULT_RRF_K = 60


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalCandidate]],
    weights: list[float] | None = None,
    k: int = DEFAULT_RRF_K,
) -> list[RetrievalCandidate]:
    """Fuse ranked lists by rank position: score = sum(weight / (k + rank)).

    Ranks are used instead of raw scores because cosine similarity and BM25 are
    not on a comparable scale.
    """
    if weights is None:
        weights = [1.0] * len(ranked_lists)
    if len(weights) != len(ranked_lists):
        raise ValueError("weights must have one entry per ranked list.")

    scores: dict[int, float] = defaultdict(float)
    sources: dict[int, list[str]] = defaultdict(list)

    for candidates, weight in zip(ranked_lists, weights):
        for candidate in candidates:
            scores[candidate.vector_id] += weight / (k + candidate.rank)
            if candidate.source not in sources[candidate.vector_id]:
                sources[candidate.vector_id].append(candidate.source)

    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [
        RetrievalCandidate(
            vector_id=vector_id,
            score=score,
            rank=position,
            source="+".join(sources[vector_id]),
        )
        for position, (vector_id, score) in enumerate(ordered, start=1)
    ]
