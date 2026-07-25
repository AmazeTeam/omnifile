"""CrossEncoderReranker: a real (small) cross-encoder model, no mocks.

Runs without a database -- the reranker operates purely on already-resolved
SearchResult objects in memory, unlike the rest of the retrieval layer.
"""
from __future__ import annotations

import pytest

from omnifile.modules.retrieval.infrastructure.cross_encoder_reranker import (
    CrossEncoderReranker,
)
from omnifile.modules.shared.schemas import SearchResult


@pytest.fixture(scope="module")
def reranker() -> CrossEncoderReranker:
    """Load the real model once for the module (it is expensive)."""
    return CrossEncoderReranker()


def _result(vector_id: int, text: str, score: float, rank: int) -> SearchResult:
    return SearchResult(
        vector_id=vector_id, job_id=f"job-{vector_id}", chunk_index=0,
        text=text, score=score, rank=rank, sources=["dense"],
    )


# A query with one clearly relevant passage, one clearly irrelevant one, and
# one loosely related one -- deliberately given retrieval scores/ranks that
# DISAGREE with true relevance, so a passthrough (no real reranking) would
# fail these assertions.
QUERY = "What is the capital of France?"
RELEVANT = _result(1, "Paris is the capital and most populous city of France.", score=0.10, rank=3)
IRRELEVANT = _result(2, "Bananas are a good source of potassium and fiber.", score=0.90, rank=1)
LOOSE = _result(3, "France is a country in Western Europe with a rich history.", score=0.50, rank=2)


def test_rerank_promotes_the_truly_relevant_passage(reranker):
    reranked = reranker.rerank(QUERY, [IRRELEVANT, LOOSE, RELEVANT], top_k=3)

    assert [r.vector_id for r in reranked] == [1, 3, 2]
    assert [r.rank for r in reranked] == [1, 2, 3]


def test_rerank_preserves_retrieval_score_and_replaces_score(reranker):
    reranked = reranker.rerank(QUERY, [IRRELEVANT, RELEVANT], top_k=2)

    top = next(r for r in reranked if r.vector_id == 1)
    assert top.retrieval_score == 0.10  # the original (pre-rerank) score
    assert top.score != 0.10  # replaced by the cross-encoder's own score


def test_rerank_tags_sources_with_rerank(reranker):
    reranked = reranker.rerank(QUERY, [RELEVANT], top_k=1)
    assert "rerank" in reranked[0].sources
    assert "dense" in reranked[0].sources  # original sources kept, not dropped


def test_rerank_respects_top_k(reranker):
    reranked = reranker.rerank(QUERY, [IRRELEVANT, LOOSE, RELEVANT], top_k=1)
    assert len(reranked) == 1
    assert reranked[0].vector_id == 1  # the one genuinely relevant result


def test_rerank_empty_input_returns_empty(reranker):
    assert reranker.rerank(QUERY, [], top_k=5) == []


def test_reranker_loads_on_a_real_device(reranker):
    assert reranker.device in ("cuda", "cpu")
