"""RRF fusion is a pure function; these tests use no I/O and no mocks."""
from __future__ import annotations

import pytest

from omnifile.modules.shared.schemas import RetrievalCandidate
from omnifile.modules.retrieval.domain.fusion import reciprocal_rank_fusion


def _ranked(vector_ids: list[int], source: str) -> list[RetrievalCandidate]:
    return [
        RetrievalCandidate(vector_id=v, score=1.0 / rank, rank=rank, source=source)
        for rank, v in enumerate(vector_ids, start=1)
    ]


def test_empty_input_returns_empty():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_single_list_preserves_order():
    fused = reciprocal_rank_fusion([_ranked([10, 20, 30], "dense")])
    assert [c.vector_id for c in fused] == [10, 20, 30]
    assert [c.rank for c in fused] == [1, 2, 3]


def test_document_in_both_lists_outranks_document_in_one():
    # 20 is 2nd for dense and 1st for sparse; 10 is 1st for dense only.
    dense = _ranked([10, 20], "dense")
    sparse = _ranked([20, 30], "sparse")

    fused = reciprocal_rank_fusion([dense, sparse])

    assert fused[0].vector_id == 20
    assert fused[0].source == "dense+sparse"


def test_scores_match_the_rrf_formula():
    fused = reciprocal_rank_fusion([_ranked([10, 20], "dense")], k=60)
    assert fused[0].score == pytest.approx(1 / 61)
    assert fused[1].score == pytest.approx(1 / 62)


def test_weights_shift_the_ordering():
    dense = _ranked([10], "dense")
    sparse = _ranked([20], "sparse")

    assert reciprocal_rank_fusion([dense, sparse], weights=[2.0, 1.0])[0].vector_id == 10
    assert reciprocal_rank_fusion([dense, sparse], weights=[1.0, 2.0])[0].vector_id == 20


def test_smaller_k_amplifies_rank_differences():
    dense = _ranked([10, 20, 30], "dense")
    spread_small_k = reciprocal_rank_fusion([dense], k=1)
    spread_large_k = reciprocal_rank_fusion([dense], k=1000)

    small = spread_small_k[0].score - spread_small_k[1].score
    large = spread_large_k[0].score - spread_large_k[1].score
    assert small > large


def test_ties_break_deterministically_by_vector_id():
    a = reciprocal_rank_fusion([_ranked([30, 10], "x"), _ranked([10, 30], "y")])
    b = reciprocal_rank_fusion([_ranked([10, 30], "y"), _ranked([30, 10], "x")])
    assert [c.vector_id for c in a] == [c.vector_id for c in b]


def test_mismatched_weights_raise():
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([_ranked([1], "dense")], weights=[1.0, 1.0])
