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

    # Cross-encoder reranking: off by default (extra latency + a second
    # model load), opt-in per RetrievalConfig instance -- see
    # retrieval/infrastructure/cross_encoder_reranker.py.
    use_reranker: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_batch_size: int = 32
    # How many fused candidates get resolved (real text fetched) and handed
    # to the reranker before truncating to top_k -- the reranker's job is
    # picking the best few out of a wider pool than top_k alone would see.
    rerank_candidates: int = 50
