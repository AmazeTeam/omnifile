"""Sparse (BM25) retrieval over the permanently stored chunks.

Uses rank_bm25 directly: it is the implementation LangChain's BM25Retriever
wraps, and langchain-community is sunset.
"""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from nltk.stem import PorterStemmer
from rank_bm25 import BM25Okapi

from omnifile.modules.retrieval.contracts.search_interface import IRetriever
from omnifile.modules.shared.schemas import RetrievalCandidate

if TYPE_CHECKING:
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore

logger = logging.getLogger(__name__)

_TOKEN = re.compile(r"\w+")
_STEMMER = PorterStemmer()

# Hardcoded rather than nltk.corpus.stopwords: that corpus needs an
# nltk.download() at runtime (a network call), which we don't want as an
# indexing-time dependency. Covers common English function words that add
# noise to BM25 without carrying retrieval signal.
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "if", "so", "of", "in", "on", "at",
    "to", "for", "with", "by", "from", "as", "is", "are", "was", "were", "be",
    "been", "being", "this", "that", "these", "those", "it", "its", "into",
    "than", "then", "there", "here", "not", "no", "do", "does", "did", "can",
    "could", "will", "would", "should", "may", "might", "have", "has", "had",
    "i", "you", "he", "she", "we", "they", "them", "his", "her", "their",
})


def tokenize(text: str) -> list[str]:
    """Shared tokenizer. Index and query MUST use this same function.

    Lowercases, splits on word boundaries, drops stopwords, then stems what's
    left (Porter) so morphological variants ("running"/"runs"/"run") collapse
    to the same BM25 term instead of scoring as unrelated tokens.
    """
    words = _TOKEN.findall(text.lower())
    return [_STEMMER.stem(w) for w in words if w not in _STOPWORDS]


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

    def retrieve(
        self, query: str, top_k: int, allowed_vector_ids: set[int] | None = None
    ) -> list[RetrievalCandidate]:
        if self._bm25 is None:
            logger.debug("Sparse retrieval skipped: BM25 corpus is empty.")
            return []

        tokens = tokenize(query)
        if not tokens:
            return []

        # BM25 scoring itself still runs against the full corpus -- its IDF
        # statistics are a property of the whole index, not something to
        # recompute per query -- but candidates are restricted to
        # allowed_vector_ids BEFORE the sort/top_k slice, same point in the
        # pipeline the dense retriever applies its own filter. This is what
        # keeps a narrow scope from being starved by chunks outside it
        # crowding the top_k window.
        scores = self._bm25.get_scores(tokens)
        candidates = enumerate(scores)
        if allowed_vector_ids is not None:
            candidates = (
                (i, s) for i, s in candidates if self._vector_ids[i] in allowed_vector_ids
            )
        ordered = sorted(
            ((i, s) for i, s in candidates if s > 0),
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
