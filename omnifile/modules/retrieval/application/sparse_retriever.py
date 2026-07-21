"""Sparse (BM25) retrieval over the permanently stored chunks.

Uses rank_bm25 directly: it is the implementation LangChain's BM25Retriever
wraps, and langchain-community is sunset.
"""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from rank_bm25 import BM25Okapi

from omnifile.modules.retrieval.contracts.search_interface import IRetriever
from omnifile.modules.shared.schemas import RetrievalCandidate

if TYPE_CHECKING:
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore

logger = logging.getLogger(__name__)

_TOKEN = re.compile(r"\w+")


def tokenize(text: str) -> list[str]:
    """Shared tokenizer. Index and query MUST use this same function."""
    return _TOKEN.findall(text.lower())


class BM25Retriever(IRetriever):
    """Scores the query against an in-memory BM25 index of stored chunks.

    Unlike the dense retriever, this holds a materialised copy of the corpus, so
    it goes stale as documents are indexed. ``refresh()`` rebuilds it and must be
    called after an ingestion run (see ISearchService.refresh).
    """

    def __init__(self, chunk_store: "ChunkStore") -> None:
        self._chunk_store = chunk_store
        self._vector_ids: list[int] = []
        self._bm25: BM25Okapi | None = None
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the BM25 index from PostgreSQL. Call after new documents index."""
        chunks = self._chunk_store.get_all()
        self._vector_ids = [c.vector_id for c in chunks]
        corpus = [tokenize(c.text) for c in chunks]
        self._bm25 = BM25Okapi(corpus) if corpus else None
        logger.info("BM25 index built over %d chunks.", len(corpus))

    def retrieve(self, query: str, top_k: int) -> list[RetrievalCandidate]:
        if self._bm25 is None:
            logger.debug("Sparse retrieval skipped: BM25 corpus is empty.")
            return []

        tokens = tokenize(query)
        if not tokens:
            return []

        scores = self._bm25.get_scores(tokens)
        ordered = sorted(
            ((i, s) for i, s in enumerate(scores) if s > 0),
            key=lambda pair: -pair[1],
        )[:top_k]

        return [
            RetrievalCandidate(
                vector_id=self._vector_ids[index],
                score=float(score),
                rank=rank,
                source="sparse",
            )
            for rank, (index, score) in enumerate(ordered, start=1)
        ]
