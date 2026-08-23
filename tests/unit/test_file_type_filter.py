"""Search's extensible filter system (Query.filters), exercised through its
first field, extension.

Extension is known per-file, up front, in the permanent metadata table --
unlike source_type (which lives on the chunk and can only be resolved after
fusion), filter clauses for extension/size/dates/folder resolve to job_ids,
then vector_ids, BEFORE retrieval, the same mechanism the scoped-Ask feature
already uses for job_ids. These tests exercise that resolution and its
composition with job_ids scoping; fakes only -- see
tests/unit/test_relevance_gate.py for the sibling gate tests this file's
fakes are styled after, and tests/unit/test_search_filters.py for tests of
the generic mechanism itself (registry, other fields, the source_type
guard).
"""
from __future__ import annotations

import pytest

from omnifile.config.retrieval import RetrievalConfig
from omnifile.modules.retrieval.application.search_services import HybridSearchService
from omnifile.modules.shared.schemas import ChunkRecord, FilterClause, Query, RetrievalCandidate


class FakeRetriever:
    """Unlike test_relevance_gate.py's FakeRetriever, this one actually
    respects allowed_vector_ids -- these tests are specifically about
    whether the resolved scope narrows what a retriever sees."""

    def __init__(self, ids: list[int]) -> None:
        self._ids = ids

    def retrieve(
        self, text: str, top_k: int, allowed_vector_ids: set[int] | None = None
    ) -> list[RetrievalCandidate]:
        ids = self._ids if allowed_vector_ids is None else [
            i for i in self._ids if i in allowed_vector_ids
        ]
        return [
            RetrievalCandidate(vector_id=i, score=1.0 / (r + 1), rank=r + 1, source="fake")
            for r, i in enumerate(ids[:top_k])
        ]

    def refresh(self) -> None:
        pass


class FakeChunkStore:
    """vector_id -> job_id, e.g. {1: "job-1", ...}; get_vector_ids_by_jobs
    reverses that mapping, matching what HybridSearchService._resolve_scope
    and ._resolve_filters both call."""

    def __init__(self, job_by_vector: dict[int, str]) -> None:
        self._job_by_vector = job_by_vector

    def get_vector_ids_by_jobs(self, job_ids: list[str]) -> list[int]:
        wanted = set(job_ids)
        return [v for v, j in self._job_by_vector.items() if j in wanted]

    def get_by_vector_ids(self, vector_ids: list[int]) -> list[ChunkRecord]:
        return [
            ChunkRecord(
                vector_id=v, job_id=self._job_by_vector[v], chunk_index=0,
                text=f"passage {v}",
            )
            for v in vector_ids
            if v in self._job_by_vector
        ]


class FakeMetadataDB:
    """extension -> job_ids, scripted per test. list_job_ids_matching only
    understands a single "extension"/"in" clause here, which is all these
    tests exercise -- test_search_filters.py covers the other fields."""

    def __init__(self, job_ids_by_extension: dict[str, list[str]]) -> None:
        self._by_extension = job_ids_by_extension

    def list_job_ids_matching(self, filters: list[FilterClause]) -> list[str]:
        job_ids: list[str] = []
        for clause in filters:
            assert clause.field == "extension" and clause.operator == "in"
            for ext in clause.value:
                job_ids.extend(self._by_extension.get(ext, []))
        return job_ids


def _extension_filter(*extensions: str) -> list[FilterClause]:
    return [FilterClause(field="extension", operator="in", value=list(extensions))]


# vector_id 1 -> job-1 (pdf), 2 -> job-2 (docx), 3 -> job-3 (pdf), 4 -> job-4 (docx)
JOB_BY_VECTOR = {1: "job-1", 2: "job-2", 3: "job-3", 4: "job-4"}
JOB_IDS_BY_EXTENSION = {"pdf": ["job-1", "job-3"], "docx": ["job-2", "job-4"]}


def _service() -> HybridSearchService:
    ids = list(JOB_BY_VECTOR)
    chunk_store = FakeChunkStore(JOB_BY_VECTOR)
    return HybridSearchService(
        dense=FakeRetriever(ids),
        sparse=FakeRetriever(ids),
        chunk_store=chunk_store,
        config=RetrievalConfig(use_reranker=False),
        metadata_db=FakeMetadataDB(JOB_IDS_BY_EXTENSION),
        reranker=None,
    )


def test_filters_none_is_unfiltered_regression_check():
    """Adding Query.filters must not change behaviour when left at its
    default (None) -- same regression-guard shape as the job_ids test."""
    results = _service().search(Query(text="anything", top_k=10))
    assert {r.vector_id for r in results} == set(JOB_BY_VECTOR)


def test_extension_filter_narrows_to_matching_files():
    results = _service().search(Query(text="anything", top_k=10, filters=_extension_filter("pdf")))
    assert {r.vector_id for r in results} == {1, 3}


def test_extension_filter_resolving_to_zero_vector_ids_returns_empty():
    """A file type with no indexed files matching it -- not "unfiltered",
    genuinely nothing to search, no fallback to the whole index."""
    service = HybridSearchService(
        dense=FakeRetriever(list(JOB_BY_VECTOR)),
        sparse=FakeRetriever(list(JOB_BY_VECTOR)),
        chunk_store=FakeChunkStore(JOB_BY_VECTOR),
        config=RetrievalConfig(use_reranker=False),
        metadata_db=FakeMetadataDB({"pdf": ["job-99"]}),  # a job with no chunks
        reranker=None,
    )
    assert service.search(Query(text="anything", top_k=10, filters=_extension_filter("pdf"))) == []


def test_extension_filter_intersects_with_job_ids_scope_rather_than_union_or_override():
    """job_ids (Ask-style attachment scope) and filters (this feature) must
    compose by intersection: scoped to job-1/job-2, filtered to pdf-only ->
    only job-1's vector_id survives (job-2 is docx, job-3 is pdf but out of
    scope)."""
    results = _service().search(
        Query(text="anything", top_k=10, job_ids=["job-1", "job-2"], filters=_extension_filter("pdf"))
    )
    assert {r.vector_id for r in results} == {1}


def test_unknown_extension_raises_at_construction():
    with pytest.raises(ValueError):
        FilterClause(field="extension", operator="in", value=["exe"])


def test_filters_empty_list_raises_at_construction():
    with pytest.raises(ValueError):
        Query(text="anything", filters=[])


def test_bare_doc_is_a_known_extension():
    """Regression guard: the frontend's "Word" filter category expands to
    both docx and doc (file-type.ts's TYPES map has both), but an earlier
    version of KNOWN_SEARCH_EXTENSIONS only listed docx -- found live by
    actually selecting Word in the UI, which 400'd. Every extension
    file-type.ts's TYPES map recognizes must be accepted here."""
    FilterClause(field="extension", operator="in", value=["doc"])  # must not raise
