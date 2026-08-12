"""Turning a reranker score into a number a person can read.

``SearchResult.score`` changes meaning depending on how the result was
produced: an RRF fusion value (~0.016) without a reranker, a cross-encoder
logit (-9..+9) with one. Neither is a percentage, and displaying either
directly is how Ask showed an irrelevant PDF at "100%" and Search showed
"-309%".

This is the single definition of what may be shown, so the two surfaces cannot
drift apart again.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import SearchResult


def relevance_of(result: "SearchResult") -> float | None:
    """Calibrated relevance in 0..1, or None when nothing measured it.

    ``retrieval_score`` is populated only by the reranker (it preserves the
    pre-rerank fusion score), so its presence is what marks ``score`` as a
    cross-encoder logit rather than an RRF value. Without a reranker there is
    no calibrated number to report, and reporting one anyway means inventing
    it.

    Logistic squashing because ms-marco cross-encoders are trained with a
    binary relevance objective: the logit's sign is the model's own decision
    boundary, so sigmoid(0) = 0.5 lands exactly on "undecided".
    """
    if result.retrieval_score is None:
        return None
    return 1.0 / (1.0 + math.exp(-float(result.score)))
