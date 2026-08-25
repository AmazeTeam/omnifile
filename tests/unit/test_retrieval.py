"""Retrieval tests: real rank_bm25, a real PgVectorStore, no mocks.

Requires a running PostgreSQL + pgvector instance: set METADATA_DATABASE_URL
(same convention as tests/unit/test_metadata_storage.py). Skipped otherwise.
The only substitute is an in-memory ChunkStore (a real implementation of the
port, not a mock).
"""
from __future__ import annotations

import os

import numpy as np
import pytest

from omnifile.config.retrieval import RetrievalConfig
from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
from omnifile.modules.retrieval.application.dense_retriever import DenseRetriever
from omnifile.modules.retrieval.application.search_services import HybridSearchService
from omnifile.modules.retrieval.application.sparse_retriever import BM25Retriever, tokenize
from omnifile.modules.retrieval.contracts.search_interface import IRetriever
from omnifile.modules.retrieval.infrastructure.cross_encoder_reranker import (
    CrossEncoderReranker,
)
from omnifile.modules.shared.schemas import (
    ChunkRecord,
    EmbeddingResult,
    Query,
    RetrievalCandidate,
    SearchStrategy,
)
from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)

# Matches the real embedding model's dimension (all-MiniLM-L6-v2) so this
# module can share the `vectors` table with every other pgvector-backed test
# without racing another file over the column's fixed width.
DIM = 384


class InMemoryMetadataDB:
    """Minimal stand-in for MetadataDB -- these tests don't exercise the
    filter system, so a no-match-anything fake is enough to satisfy
    HybridSearchService's constructor."""

    def list_job_ids_matching(self, filters) -> list[str]:
        return []


class InMemoryChunkStore(ChunkStore):
    """Real in-memory implementation of the ChunkStore port."""

    def __init__(self) -> None:
        self.chunks: dict[int, ChunkRecord] = {}
        self.calls = 0

    def save_many(self, records: list[ChunkRecord]) -> None:
        for chunk in records:
            self.chunks[chunk.vector_id] = chunk

    def get_by_vector_ids(self, vector_ids: list[int]) -> list[ChunkRecord]:
        self.calls += 1
        return [self.chunks[v] for v in vector_ids if v in self.chunks]

    def get_all(self) -> list[ChunkRecord]:
        return list(self.chunks.values())

    def get_vector_ids_by_job(self, job_id: str) -> list[int]:
        return sorted(v for v, c in self.chunks.items() if c.job_id == job_id)

    def delete_by_job_id(self, job_id: str) -> None:
        for vector_id in [v for v, c in self.chunks.items() if c.job_id == job_id]:
            del self.chunks[vector_id]


class KeywordEmbedder(EmbeddingService):
    """Deterministic bag-of-keywords embedder; no model download required.

    The indicator vector is only VOCAB-long; it is zero-padded out to DIM so
    it can be stored in the shared pgvector `vectors` table alongside every
    other test module's embeddings.
    """

    # Stemmed forms (see tokenize()): "retrieval"->"retriev", "invoice"->"invoic",
    # "postgres"->"postgr". Matched against tokenize() output below, so these
    # must already be post-stem or they'd never match.
    VOCAB = ["retriev", "search", "invoic", "cat", "dog", "postgr", "faiss", "index"]

    def embed(self, chunks: list[dict], job_id: str) -> list[EmbeddingResult]:
        results = []
        for chunk in chunks:
            tokens = set(tokenize(chunk["text"]))
            vector = [1.0 if word in tokens else 0.0 for word in self.VOCAB]
            if not any(vector):
                vector[0] = 0.01
            vector = vector + [0.0] * (DIM - len(vector))
            results.append(
                EmbeddingResult(vector=vector, job_id=job_id, chunk_id=chunk["chunk_id"])
            )
        return results


CORPUS = [
    (1, "job-a", 0, "The retrieval engine performs semantic search over documents."),
    (2, "job-a", 1, "Vectors live in faiss and metadata lives in postgres."),
    (3, "job-b", 0, "Invoice INV-2024-00917 was issued to the finance department."),
    (4, "job-b", 1, "The cat sat on the mat while the dog slept nearby."),
]


@pytest.fixture
def chunk_store() -> InMemoryChunkStore:
    store = InMemoryChunkStore()
    store.save_many(
        [
            ChunkRecord(vector_id=v, job_id=j, chunk_index=i, text=t,
                        start_offset=0, end_offset=len(t))
            for v, j, i, t in CORPUS
        ]
    )
    return store


@pytest.fixture
def vector_store(chunk_store) -> PgVectorStore:
    store = PgVectorStore(dimension=DIM, embedding_model="keyword-test")
    embedder = KeywordEmbedder()
    chunks = chunk_store.get_all()
    vectors = embedder.embed(
        [{"chunk_id": c.vector_id, "text": c.text} for c in chunks], "seed"
    )
    ids = np.array([c.vector_id for c in chunks], dtype=np.int64)
    store.add(ids, np.array([v.vector for v in vectors], dtype=np.float32))
    yield store
    store.remove(ids)  # the table is shared PostgreSQL, not a per-test index


# ── BM25 (sparse) ─────────────────────────────────────────────────────────


def test_bm25_matches_rare_token_exactly(chunk_store):
    hits = BM25Retriever(chunk_store).retrieve("INV-2024-00917", top_k=5)
    assert hits[0].vector_id == 3


def test_bm25_ranks_and_sources_are_well_formed(chunk_store):
    hits = BM25Retriever(chunk_store).retrieve("retrieval search", top_k=5)
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))
    assert {h.source for h in hits} == {"sparse"}


def test_bm25_respects_top_k(chunk_store):
    assert len(BM25Retriever(chunk_store).retrieve("the", top_k=2)) <= 2


def test_bm25_empty_corpus_returns_empty():
    assert BM25Retriever(InMemoryChunkStore()).retrieve("anything", top_k=5) == []


def test_bm25_unmatched_query_returns_empty(chunk_store):
    assert BM25Retriever(chunk_store).retrieve("zzzzznotpresent", top_k=5) == []


def test_bm25_refresh_picks_up_new_chunks(chunk_store):
    retriever = BM25Retriever(chunk_store)
    assert retriever.retrieve("kubernetes", top_k=5) == []

    chunk_store.save_many(
        [ChunkRecord(vector_id=99, job_id="job-c", chunk_index=0,
                     text="Kubernetes orchestrates containers.")]
    )
    retriever.refresh()
    assert retriever.retrieve("kubernetes", top_k=5)[0].vector_id == 99


def test_tokenizer_is_case_insensitive():
    assert tokenize("Retrieval ENGINE") == ["retriev", "engin"]


def test_tokenizer_stems_morphological_variants_to_the_same_term():
    assert tokenize("running") == tokenize("runs") == ["run"]


def test_tokenizer_drops_stopwords():
    assert tokenize("the a of in") == []


def test_bm25_stemming_matches_query_variant_to_indexed_variant(chunk_store):
    # "search" query should still find a chunk that only contains "searches"/
    # "searching" once both are stemmed to the same BM25 term.
    chunk_store.save_many(
        [ChunkRecord(vector_id=98, job_id="job-d", chunk_index=0,
                     text="The system supports searching large document sets.")]
    )
    retriever = BM25Retriever(chunk_store)
    hits = retriever.retrieve("search", top_k=5)
    assert 98 in [h.vector_id for h in hits]


# ── Dense + vector_id resolution ──────────────────────────────────────────


def test_dense_retrieval_returns_semantically_closest_chunk(vector_store):
    hits = DenseRetriever(KeywordEmbedder(), vector_store).retrieve(
        "retrieval search", top_k=4
    )
    assert hits[0].vector_id == 1
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))


def test_dense_vector_ids_resolve_back_to_chunks(vector_store, chunk_store):
    hits = DenseRetriever(KeywordEmbedder(), vector_store).retrieve("faiss postgres", top_k=2)

    resolved = chunk_store.get_by_vector_ids([h.vector_id for h in hits])
    assert resolved
    assert all(isinstance(c.text, str) and c.text for c in resolved)
    assert resolved[0].vector_id == hits[0].vector_id


def test_dense_on_empty_index_returns_empty():
    empty = PgVectorStore(dimension=DIM, embedding_model="keyword-test")
    assert DenseRetriever(KeywordEmbedder(), empty).retrieve("anything", top_k=3) == []


# ── Hybrid search service ─────────────────────────────────────────────────


@pytest.fixture
def service(vector_store, chunk_store) -> HybridSearchService:
    return HybridSearchService(
        dense=DenseRetriever(KeywordEmbedder(), vector_store),
        sparse=BM25Retriever(chunk_store),
        chunk_store=chunk_store,
        config=RetrievalConfig(),
        metadata_db=InMemoryMetadataDB(),
    )


def test_hybrid_returns_resolved_text(service):
    results = service.search(Query(text="retrieval search", top_k=3))
    assert results
    assert results[0].text
    assert results[0].job_id
    assert [r.rank for r in results] == list(range(1, len(results) + 1))


def test_hybrid_finds_rare_token_that_dense_alone_ranks_poorly(service, vector_store):
    """The invoice number is out-of-vocabulary for the embedder; BM25 rescues it."""
    dense_only = DenseRetriever(KeywordEmbedder(), vector_store).retrieve("INV-2024-00917", top_k=4)
    assert not dense_only or dense_only[0].vector_id != 3

    results = service.search(Query(text="INV-2024-00917", top_k=3))
    assert results[0].vector_id == 3
    assert "sparse" in results[0].sources


def test_hybrid_marks_results_found_by_both_retrievers(service):
    results = service.search(Query(text="retrieval search", top_k=4))
    assert any(len(r.sources) == 2 for r in results)


def test_strategy_dense_and_sparse_are_honoured(service):
    assert service.search(Query(text="faiss", top_k=3, strategy=SearchStrategy.DENSE))
    sparse = service.search(Query(text="invoice", top_k=3, strategy=SearchStrategy.SPARSE))
    assert sparse[0].vector_id == 3


def test_strategy_accepts_a_plain_string(service):
    """SearchStrategy is a str Enum, so an API layer may pass the raw string.

    ``sources`` is the observable: a query that fell through to hybrid would
    report contributions from both retrievers.
    """
    dense_only = service.search(Query(text="retrieval search", top_k=4, strategy="dense"))
    assert dense_only
    assert all(r.sources == ["dense"] for r in dense_only)

    sparse_only = service.search(Query(text="invoice", top_k=3, strategy="sparse"))
    assert sparse_only[0].vector_id == 3
    assert all(r.sources == ["sparse"] for r in sparse_only)

    hybrid = service.search(Query(text="retrieval search", top_k=4))
    assert any(len(r.sources) == 2 for r in hybrid)


def test_top_k_is_clamped_to_max(service):
    service._config = RetrievalConfig(max_top_k=2)
    assert len(service.search(Query(text="the", top_k=50))) <= 2


def test_resolution_is_a_single_batched_call(service, chunk_store):
    before = chunk_store.calls
    service.search(Query(text="retrieval search postgres", top_k=4))
    assert chunk_store.calls - before == 1


def test_empty_query_is_rejected():
    with pytest.raises(ValueError):
        Query(text="   ")


def test_failing_retriever_degrades_instead_of_raising(service):
    class Broken(IRetriever):
        def retrieve(
            self, query: str, top_k: int, allowed_vector_ids: set[int] | None = None
        ) -> list[RetrievalCandidate]:
            raise RuntimeError("index unavailable")

    service._dense = Broken()
    results = service.search(Query(text="invoice", top_k=3))
    assert results[0].vector_id == 3


def test_unresolvable_vector_id_is_skipped(service, chunk_store):
    del chunk_store.chunks[3]
    results = service.search(Query(text="invoice", top_k=3))
    assert all(r.vector_id != 3 for r in results)


def test_refresh_rebuilds_sparse_and_is_safe_for_dense(service, chunk_store):
    """ISearchService.refresh() is what callers run after an ingestion pass."""
    assert not service.search(Query(text="kubernetes", top_k=3, strategy="sparse"))

    chunk_store.save_many(
        [ChunkRecord(vector_id=99, job_id="job-c", chunk_index=0,
                     text="Kubernetes orchestrates containers.")]
    )
    service.refresh()  # dense refresh is a no-op; sparse genuinely rebuilds

    results = service.search(Query(text="kubernetes", top_k=3, strategy="sparse"))
    assert results[0].vector_id == 99


# ── File/folder-scoped search (Query.job_ids) ─────────────────────────────


def test_dense_retrieve_respects_allowed_vector_ids(vector_store):
    """job-a owns vector_ids 1-2; scoping to job-a must exclude job-b's
    invoice chunk (vector_id 3) even though it would otherwise win."""
    hits = DenseRetriever(KeywordEmbedder(), vector_store).retrieve(
        "invoice", top_k=5, allowed_vector_ids={1, 2}
    )
    assert all(h.vector_id in {1, 2} for h in hits)


def test_sparse_retrieve_respects_allowed_vector_ids(chunk_store):
    hits = BM25Retriever(chunk_store).retrieve(
        "INV-2024-00917", top_k=5, allowed_vector_ids={1, 2}
    )
    assert hits == []  # the only matching chunk (vector_id 3) is out of scope


def test_hybrid_search_scoped_to_job_excludes_other_jobs(service):
    """Scoping to job-a's own vector_ids (1, 2) must never surface job-b's
    content, even for a query that unscoped hybrid search resolves to job-b."""
    unscoped = service.search(Query(text="invoice", top_k=3))
    assert unscoped[0].job_id == "job-b"

    scoped = service.search(Query(text="invoice", top_k=3, job_ids=["job-a"]))
    assert all(r.job_id == "job-a" for r in scoped)


def test_hybrid_search_scoped_to_matching_job_still_finds_it(service):
    scoped = service.search(Query(text="invoice", top_k=3, job_ids=["job-b"]))
    assert scoped
    assert scoped[0].vector_id == 3


def test_hybrid_search_scope_with_no_indexed_content_returns_empty(service):
    """A scope that resolves to zero vector_ids (e.g. an attached file with no
    chunks) must return [] -- never silently fall back to the full index."""
    results = service.search(Query(text="invoice", top_k=3, job_ids=["job-nonexistent"]))
    assert results == []


def test_hybrid_search_scope_of_literal_empty_list_returns_empty_not_unscoped():
    """job_ids=[] (every attached file/folder turned out unindexed -- a real,
    deliberate scope, distinct from job_ids=None) must behave exactly like a
    scope that resolved to nothing: return [], never fall back to searching
    the whole index. Regression guard for a real bug: Query used to reject
    [] outright with a ValueError (crashing the whole /ask SSE stream)."""
    from omnifile.modules.shared.schemas import Query as _Query

    query = _Query(text="anything", top_k=10, job_ids=[])  # must not raise
    assert query.job_ids == []


def test_hybrid_search_scope_of_literal_empty_list_returns_empty(service):
    results = service.search(Query(text="invoice", top_k=3, job_ids=[]))
    assert results == []


def test_hybrid_search_scope_filters_before_fusion_not_after(service, chunk_store):
    """The bug this feature deliberately avoids: a post-hoc filter (applied
    after RRF fusion, like the existing source_type filter) can starve out a
    real in-scope match that ranked outside the unfiltered candidate pool.
    Verified by inspecting what each retriever actually received: both must
    see allowed_vector_ids BEFORE they produce candidates, not after."""

    class SpyRetriever(IRetriever):
        def __init__(self, wrapped: IRetriever) -> None:
            self._wrapped = wrapped
            self.seen_allowed_vector_ids: "object" = "not called"

        def retrieve(self, query, top_k, allowed_vector_ids=None):
            self.seen_allowed_vector_ids = allowed_vector_ids
            return self._wrapped.retrieve(query, top_k, allowed_vector_ids)

        def refresh(self) -> None:
            self._wrapped.refresh()

    dense_spy = SpyRetriever(service._dense)
    sparse_spy = SpyRetriever(service._sparse)
    service._dense = dense_spy
    service._sparse = sparse_spy

    service.search(Query(text="retrieval search", top_k=3, job_ids=["job-a"]))

    expected = set(chunk_store.get_vector_ids_by_job("job-a"))
    assert dense_spy.seen_allowed_vector_ids == expected
    assert sparse_spy.seen_allowed_vector_ids == expected


def test_unscoped_search_is_unaffected_by_job_ids_field_existing(service):
    """Regression guard: adding Query.job_ids must not change behaviour when
    it's left at its default (None)."""
    results = service.search(Query(text="retrieval search", top_k=3))
    assert results
    assert results[0].job_id == "job-a"


# ── Reranker integration (real model, no mocks) ───────────────────────────


def test_hybrid_search_applies_reranker_when_configured(vector_store, chunk_store):
    """A rare, out-of-vocabulary-for-the-embedder token (like the sparse/hybrid
    tests above) is exactly where a text-aware reranker should also win: the
    cross-encoder reads the real chunk text, not the KeywordEmbedder's bag-of-
    words vector, so it should still surface the invoice chunk correctly."""
    reranking_service = HybridSearchService(
        dense=DenseRetriever(KeywordEmbedder(), vector_store),
        sparse=BM25Retriever(chunk_store),
        chunk_store=chunk_store,
        config=RetrievalConfig(use_reranker=True, rerank_candidates=10),
        metadata_db=InMemoryMetadataDB(),
        reranker=CrossEncoderReranker(),
    )

    results = reranking_service.search(Query(text="INV-2024-00917", top_k=3))

    assert results[0].vector_id == 3
    assert "rerank" in results[0].sources
    # Reranking replaces `score`; the pre-rerank (fusion) score is preserved
    # separately so the two can be compared/debugged.
    assert results[0].retrieval_score is not None
