"""Retrieval runtime configuration."""
from __future__ import annotations

from dataclasses import dataclass

from omnifile.modules.retrieval.domain.fusion import DEFAULT_RRF_K


@dataclass
class RetrievalConfig:
    """Tunables for the hybrid search service; never changes what it returns."""

    default_top_k: int = 10
    max_top_k: int = 100

    # Each retriever fetches top_k * candidate_multiplier so a document ranked
    # well by one retriever and just outside the other's cut still gets fused.
    candidate_multiplier: int = 4

    rrf_k: int = DEFAULT_RRF_K
    dense_weight: float = 1.0
    sparse_weight: float = 1.0
