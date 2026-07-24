"""Contract implemented by every reranker."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import SearchResult


class IReranker(ABC):
    """Re-scores and re-orders already-resolved search results using the
    actual query+passage text (not just embedding similarity), then returns
    the best top_k. Implementation-agnostic: HybridSearchService only knows
    this contract, never a concrete model -- mirrors IRetriever's split from
    DenseRetriever/BM25Retriever.
    """

    @abstractmethod
    def rerank(self, query: str, results: "list[SearchResult]", top_k: int) -> "list[SearchResult]":
        """Return the best ``top_k`` of ``results``, re-ordered best-first."""
