"""Cross-encoder reranker (sentence-transformers CrossEncoder).

Design notes:
    - The model loads ONCE in __init__ and is reused for every rerank() call
      -- the same pattern LocalEmbeddingService already uses for its
      SentenceTransformer, so a reranker is cheap to call per-query despite
      being expensive to construct.
    - Device auto-detects CUDA (falls back to CPU on machines without one,
      so unit tests and teammates without a GPU still work, just slower).
    - All candidate pairs go through ONE batched model.predict() call, not
      one call per pair -- this is what actually matters for throughput, far
      more than which device the model happens to run on.
    - Deliberately NO "skip reranking if candidates <= top_k" shortcut: a
      batched call over a small pool is already cheap (cost scales with pool
      size), and reranking can still improve the ORDER even when it can't
      filter anything out -- skipping would trade away that reordering value
      for a saving too small to matter.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from omnifile.modules.retrieval.contracts.reranker import IReranker

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import SearchResult

logger = logging.getLogger(__name__)


class CrossEncoderReranker(IReranker):
    """Scores each (query, passage) pair directly through a cross-encoder --
    slower per-pair than embedding cosine similarity, but far more accurate,
    since it sees the actual query and passage together instead of comparing
    two independently-computed vectors. Only practical over a small
    candidate pool (see RetrievalConfig.rerank_candidates), not the whole
    corpus -- that is what dense/sparse retrieval + fusion are for.
    """

    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        device: str | None = None,
        batch_size: int = 32,
    ) -> None:
        from sentence_transformers import CrossEncoder

        if device is None:
            import torch

            device = "cuda" if torch.cuda.is_available() else "cpu"

        self.model_name = model_name
        self.device = device
        self._batch_size = batch_size
        self._model = CrossEncoder(model_name, device=device)
        logger.info("CrossEncoderReranker loaded %s on %s", model_name, device)

    def rerank(self, query: str, results: "list[SearchResult]", top_k: int) -> "list[SearchResult]":
        if not results:
            return []

        pairs = [(query, r.text) for r in results]
        scores = self._model.predict(pairs, batch_size=self._batch_size)

        order = sorted(range(len(results)), key=lambda i: scores[i], reverse=True)[:top_k]
        reranked = []
        for rank, i in enumerate(order, start=1):
            result = results[i]
            sources = list(result.sources)
            if "rerank" not in sources:
                sources.append("rerank")
            reranked.append(replace(
                result,
                score=float(scores[i]),
                retrieval_score=result.score,
                rank=rank,
                sources=sources,
            ))
        return reranked
