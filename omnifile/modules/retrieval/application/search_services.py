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
from omnifile.modules.retrieval.domain.filter_registry import FILTER_REGISTRY
from omnifile.modules.retrieval.domain.fusion import reciprocal_rank_fusion
from omnifile.modules.shared.schemas import (
    FilterClause,
    Query,
    RetrievalCandidate,
    SearchResult,
    SearchStrategy,
)

if TYPE_CHECKING:
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.reranker import IReranker

logger = logging.getLogger(__name__)


def _intersect_optional(a: set[int] | None, b: set[int] | None) -> set[int] | None:
    """None means "no constraint" for either side; only intersect when both
    are real sets, so job_ids scoping and the filters list narrow each
    other rather than one silently overriding the other."""
    if a is None:
        return b
    if b is None:
        return a
    return a & b


class HybridSearchService(ISearchService):
    """Runs dense and/or sparse retrieval, fuses with RRF, then resolves text."""

    def __init__(
        self,
        dense: IRetriever,
        sparse: IRetriever,
        chunk_store: "ChunkStore",
        config: "RetrievalConfig",
        metadata_db: "MetadataDB",
        reranker: "IReranker | None" = None,
    ) -> None:
        self._dense = dense
        self._sparse = sparse
        self._chunk_store = chunk_store
        self._config = config
        self._metadata_db = metadata_db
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

        scope_ids = self._resolve_scope(query.job_ids)
        filter_ids = self._resolve_filters(query.filters)
        allowed_vector_ids = _intersect_optional(scope_ids, filter_ids)
        if (query.job_ids is not None or query.filters is not None) and not allowed_vector_ids:
            # A real constraint (attached files/folders, a filter, or both)
            # that resolved to zero chunks -- e.g. the attached files exist
            # but have no indexed content, or no indexed file matches the
            # given filter(s). Nothing to search, and critically: no fallback
            # to the unconstrained index. An empty result here is what lets
            # AnswerService tell the difference between "the scoped files
            # don't answer this" and "nothing is indexed at all".
            return []

        fused = self._retrieve_and_fuse(query, candidate_k, allowed_vector_ids)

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
                return self._gate(
                    self._reranker.rerank(
                        query.text, resolved[: self._config.rerank_candidates], top_k
                    ),
                    query.apply_relevance_gate,
                )
            return resolved[:top_k]

        if self._reranker is not None:
            resolved = self._resolve(fused[: self._config.rerank_candidates])
            return self._gate(
                self._reranker.rerank(query.text, resolved, top_k),
                query.apply_relevance_gate,
            )

        return self._resolve(fused[:top_k])

    def _gate(self, reranked: list[SearchResult], enabled: bool) -> list[SearchResult]:
        """Drop passages the reranker judged irrelevant.

        ``top_k`` is a maximum, not a quota. Before this, retrieval always
        returned its ``top_k`` best candidates even when only one of them
        answered the question -- so a question about an employee code was sent
        to the LLM alongside four unrelated PDF pages, which wastes tokens and
        hands a prompt-injection payload a free seat in the context window for
        every unrelated document in the corpus.

        Only reranked results reach here, which is the point: the cross-encoder
        scores each (query, passage) pair on its own, so its output has an
        absolute meaning that RRF and cosine scores do not. Thresholding a
        fusion score would just be picking a rank cutoff with extra steps.

        Rank is renumbered contiguously -- callers and the UI display it, and
        "[1] [3] [4]" after filtering reads like a bug.
        """
        if not enabled or not reranked:
            return reranked

        # Two rules, because one is not enough. The floor removes passages that
        # are unrelated to anything; the margin removes the long tail when one
        # passage clearly wins. Neither alone works: a floor tuned for questions
        # discards correct keyword results, and a margin alone keeps five
        # equally-irrelevant passages whenever nothing good exists.
        best = max(r.score for r in reranked)
        margin_cutoff = best - self._config.relevance_margin
        kept = [r for r in reranked if r.score >= max(self._floor_for(r), margin_cutoff)]
        if len(kept) != len(reranked):
            logger.info(
                "Relevance gate kept %d of %d passage(s) (margin_cutoff=%.2f, best=%.2f).",
                len(kept), len(reranked), margin_cutoff, best,
            )
        return [replace(r, rank=i + 1) for i, r in enumerate(kept)]

    def _floor_for(self, result: SearchResult) -> float:
        """The absolute floor is per source_kind, not global -- see
        RetrievalConfig.image_min_relevance's docstring. A short,
        single-sentence VLM image caption scores lower against the
        cross-encoder than a prose passage does even when it is the correct
        answer, the same kind of scale difference min_relevance's own
        docstring already documents between a bare keyword and a full
        question. The shared margin_cutoff above still applies to every
        result the same way; only the absolute floor differs by kind."""
        if result.source_kind == "image":
            return self._config.image_min_relevance
        return self._config.min_relevance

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

    def _retrieve_and_fuse(
        self, query: Query, candidate_k: int, allowed_vector_ids: set[int] | None
    ) -> list[RetrievalCandidate]:
        # Compared by value, not identity: SearchStrategy is a str Enum, so a
        # caller may legitimately pass the plain string "dense" / "sparse".
        if query.strategy == SearchStrategy.DENSE:
            return self._run(self._dense, query.text, candidate_k, allowed_vector_ids)
        if query.strategy == SearchStrategy.SPARSE:
            return self._run(self._sparse, query.text, candidate_k, allowed_vector_ids)

        # Dense and sparse are independent; run them concurrently so hybrid costs
        # max(dense, sparse) rather than their sum.
        with ThreadPoolExecutor(max_workers=2) as pool:
            dense_future = pool.submit(
                self._run, self._dense, query.text, candidate_k, allowed_vector_ids
            )
            sparse_future = pool.submit(
                self._run, self._sparse, query.text, candidate_k, allowed_vector_ids
            )
            dense_hits, sparse_hits = dense_future.result(), sparse_future.result()

        return reciprocal_rank_fusion(
            [dense_hits, sparse_hits],
            weights=[self._config.dense_weight, self._config.sparse_weight],
            k=self._config.rrf_k,
        )

    def _run(
        self,
        retriever: IRetriever,
        text: str,
        top_k: int,
        allowed_vector_ids: set[int] | None = None,
    ) -> list[RetrievalCandidate]:
        """One retriever failing degrades the result set; it never fails the query."""
        try:
            return retriever.retrieve(text, top_k, allowed_vector_ids)
        except Exception:  # noqa: BLE001
            logger.exception(
                "Retriever %s failed; continuing without it.", type(retriever).__name__
            )
            return []

    def _resolve_scope(self, job_ids: list[str] | None) -> set[int] | None:
        """job_ids (a chat's attached files, folders already expanded to
        their member job_ids by the caller) -> the concrete vector ids to
        restrict both retrievers to. None (unscoped) passes straight
        through; reuses ChunkStore, the same store citations already
        resolve through -- no separate file-tracking lookup."""
        if job_ids is None:
            return None
        return set(self._chunk_store.get_vector_ids_by_jobs(job_ids))

    def _resolve_filters(self, filters: list[FilterClause] | None) -> set[int] | None:
        """Search's extensible filter system -- filters -> job_ids
        (MetadataDB, the only store that knows a file's extension/size/dates/
        folder) -> vector ids. Mirrors _resolve_scope's shape exactly, just a
        different first hop; the two results are intersected in search(),
        not one replacing the other.

        Every clause here must be pre-fusion (FILTER_REGISTRY[field]
        .resolves_pre_fusion). source_type is the one registry entry that
        isn't -- it has its own dedicated Query.source_type field and its
        own post-fusion mechanism below (_filter_by_source_type), precisely
        because it lives on the chunk, not the file, and isn't resolvable
        here. A source_type clause reaching this method means a caller built
        Query.filters incorrectly -- fail loudly rather than silently
        mis-routing it into a metadata lookup that doesn't know about it.
        """
        if filters is None:
            return None
        non_pre_fusion = [f for f in filters if not FILTER_REGISTRY[f.field].resolves_pre_fusion]
        if non_pre_fusion:
            raise ValueError(
                f"{non_pre_fusion[0].field!r} is not a pre-fusion filter; "
                "use its own dedicated Query field instead of Query.filters."
            )
        job_ids = self._metadata_db.list_job_ids_matching(filters)
        return set(self._chunk_store.get_vector_ids_by_jobs(job_ids))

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
