"""Hybrid search service: the public entry point for retrieval."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING

from omnifile.modules.retrieval.contracts.search_interface import (
    IRetriever,
    ISearchService,
)
from omnifile.modules.retrieval.domain.fusion import reciprocal_rank_fusion
from omnifile.modules.shared.schemas import (
    Query,
    RetrievalCandidate,
    SearchResult,
    SearchStrategy,
)

if TYPE_CHECKING:
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.retrieval.contracts.reranker import IReranker

logger = logging.getLogger(__name__)


class HybridSearchService(ISearchService):
    """Runs dense and/or sparse retrieval, fuses with RRF, then resolves text."""

    def __init__(
        self,
        dense: IRetriever,
        sparse: IRetriever,
        chunk_store: "ChunkStore",
        config: "RetrievalConfig",
        reranker: "IReranker | None" = None,
    ) -> None:
        self._dense = dense
        self._sparse = sparse
        self._chunk_store = chunk_store
        self._config = config
        self._reranker = reranker

    def refresh(self) -> None:
        """Rebuild retriever caches. Call after an ingestion run.

        Dense reads the vector store live so its refresh is a no-op; BM25 holds
        a materialised corpus and genuinely rebuilds.
        """
        self._dense.refresh()
        self._sparse.refresh()

    def search(self, query: Query) -> list[SearchResult]:
        top_k = min(query.top_k, self._config.max_top_k)
        candidate_k = top_k * self._config.candidate_multiplier
        if self._reranker is not None:
            # The reranker's whole job is picking the best top_k out of a
            # wider pool than top_k alone would see -- make sure fusion
            # actually has that many candidates to hand it.
            candidate_k = max(candidate_k, self._config.rerank_candidates)

        fused = self._retrieve_and_fuse(query, candidate_k)

        if query.source_type is not None:
            # source_kind lives on the chunk, not the fused candidate, so a
            # source_type filter can only be applied once chunk data is
            # resolved. Resolving the *whole* over-fetched candidate_k pool
            # (already fetched above, one batched chunk_store call -- not
            # per-candidate) rather than pre-slicing to top_k/rerank_candidates
            # first avoids silently dropping real matches that would have
            # been cut by that slice before their source_kind was ever known.
            resolved = self._filter_by_source_type(self._resolve(fused), query.source_type)
            if self._reranker is not None:
                return self._reranker.rerank(
                    query.text, resolved[: self._config.rerank_candidates], top_k
                )
            return resolved[:top_k]

        if self._reranker is not None:
            resolved = self._resolve(fused[: self._config.rerank_candidates])
            return self._reranker.rerank(query.text, resolved, top_k)

        return self._resolve(fused[:top_k])

    @staticmethod
    def _filter_by_source_type(
        results: list[SearchResult], source_type: str
    ) -> list[SearchResult]:
        # UI-facing "document"/"image" vs. the chunk's own "text"/"image"
        # source_kind -- kept as separate vocabularies deliberately (see
        # Query.source_type's docstring): "document" reads naturally in the
        # API/UI, "text" is the internal name that already existed on
        # SearchResult/Citation before this filter did.
        wanted_kind = "text" if source_type == "document" else "image"
        filtered = [r for r in results if r.source_kind == wanted_kind]
        # Re-rank contiguously from 1 -- results were ranked against the
        # unfiltered pool, so without this a filtered list reads "#2, #5,
        # #9" instead of "#1, #2, #3" wherever `rank` is displayed.
        return [replace(r, rank=i + 1) for i, r in enumerate(filtered)]

    def _retrieve_and_fuse(self, query: Query, candidate_k: int) -> list[RetrievalCandidate]:
        # Compared by value, not identity: SearchStrategy is a str Enum, so a
        # caller may legitimately pass the plain string "dense" / "sparse".
        if query.strategy == SearchStrategy.DENSE:
            return self._run(self._dense, query.text, candidate_k)
        if query.strategy == SearchStrategy.SPARSE:
            return self._run(self._sparse, query.text, candidate_k)

        # Dense and sparse are independent; run them concurrently so hybrid costs
        # max(dense, sparse) rather than their sum.
        with ThreadPoolExecutor(max_workers=2) as pool:
            dense_future = pool.submit(self._run, self._dense, query.text, candidate_k)
            sparse_future = pool.submit(self._run, self._sparse, query.text, candidate_k)
            dense_hits, sparse_hits = dense_future.result(), sparse_future.result()

        return reciprocal_rank_fusion(
            [dense_hits, sparse_hits],
            weights=[self._config.dense_weight, self._config.sparse_weight],
            k=self._config.rrf_k,
        )

    def _run(self, retriever: IRetriever, text: str, top_k: int) -> list[RetrievalCandidate]:
        """One retriever failing degrades the result set; it never fails the query."""
        try:
            return retriever.retrieve(text, top_k)
        except Exception:  # noqa: BLE001
            logger.exception(
                "Retriever %s failed; continuing without it.", type(retriever).__name__
            )
            return []

    def _resolve(self, candidates: list[RetrievalCandidate]) -> list[SearchResult]:
        """Batch-fetch chunk text for the final page only."""
        if not candidates:
            return []

        chunks = self._chunk_store.get_by_vector_ids([c.vector_id for c in candidates])
        by_vector_id = {c.vector_id: c for c in chunks}

        results: list[SearchResult] = []
        for candidate in candidates:
            chunk = by_vector_id.get(candidate.vector_id)
            if chunk is None:
                # A vector with no chunk row is an orphan (e.g. a superseded
                # version whose vector entry outlived its row). Skip rather
                # than fail: an unciteable hit is worse than one fewer result.
                logger.warning("Vector %s has no chunk row; skipping.", candidate.vector_id)
                continue
            results.append(
                SearchResult(
                    vector_id=chunk.vector_id,
                    job_id=chunk.job_id,
                    chunk_index=chunk.chunk_index,
                    text=chunk.text,
                    score=candidate.score,
                    rank=len(results) + 1,
                    sources=candidate.source.split("+"),
                    start_offset=chunk.start_offset,
                    end_offset=chunk.end_offset,
                    page_number=chunk.page_number,
                    section_title=chunk.section_title,
                    source_kind=chunk.source_kind,
                    image_index=chunk.image_index,
                )
            )
        return results
