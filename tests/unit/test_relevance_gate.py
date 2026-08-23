"""top_k is a maximum, not a quota.

Retrieval used to return its top_k best candidates regardless of whether they
answered anything. Asked "What is the employee security code?", it handed the
LLM the one document that knew the answer plus four unrelated PDF pages,
because RRF has no notion of "irrelevant" -- only of "ranked lower". Every
unrelated document in the corpus therefore got a free seat in the context
window, wasting tokens and widening the prompt-injection surface for nothing.

The gate keys off the cross-encoder because its score means something on its
own: each (query, passage) pair is judged independently, so 0.0 is the model's
decision boundary rather than a position in a list. Thresholding an RRF or
cosine score would just be choosing a rank cutoff with extra steps -- the best
of five irrelevant passages still scores highest.

Fakes here; the behaviour against the real corpus and the real cross-encoder is
verified in docs/security/RETRIEVAL_RELEVANCE.md.
"""
from __future__ import annotations

import pytest

from omnifile.config.retrieval import RetrievalConfig
from omnifile.modules.retrieval.application.search_services import HybridSearchService
from omnifile.modules.shared.schemas import (
    Query,
    RetrievalCandidate,
    SearchResult,
)


class FakeRetriever:
    def __init__(self, ids: list[int]) -> None:
        self._ids = ids

    def retrieve(
        self, text: str, top_k: int, allowed_vector_ids: set[int] | None = None
    ) -> list[RetrievalCandidate]:
        return [
            RetrievalCandidate(vector_id=i, score=1.0 / (r + 1), rank=r + 1, source="fake")
            for r, i in enumerate(self._ids[:top_k])
        ]

    def refresh(self) -> None:
        pass


class FakeChunkStore:
    def __init__(self, texts: dict[int, str], kinds: dict[int, str] | None = None) -> None:
        self._texts = texts
        self._kinds = kinds or {}

    def get_by_vector_ids(self, vector_ids):
        from omnifile.modules.shared.schemas import ChunkRecord

        return [
            ChunkRecord(
                vector_id=v, job_id=f"job-{v}", chunk_index=0, text=self._texts[v],
                source_kind=self._kinds.get(v, "text"),
            )
            for v in vector_ids
            if v in self._texts
        ]


class ScriptedReranker:
    """Returns the scores it was told to, so the gate can be tested exactly."""

    def __init__(self, scores: dict[int, float]) -> None:
        self._scores = scores

    def rerank(self, query, results, top_k):
        from dataclasses import replace

        ordered = sorted(results, key=lambda r: self._scores[r.vector_id], reverse=True)
        return [
            replace(
                r,
                score=self._scores[r.vector_id],
                retrieval_score=r.score,
                rank=i + 1,
                sources=[*r.sources, "rerank"],
            )
            for i, r in enumerate(ordered[:top_k])
        ]


class FakeMetadataDB:
    def list_job_ids_matching(self, filters) -> list[str]:
        return []


def _service(
    scores: dict[int, float], kinds: dict[int, str] | None = None, **config_kwargs
) -> HybridSearchService:
    ids = list(scores)
    texts = {i: f"passage {i}" for i in ids}
    return HybridSearchService(
        dense=FakeRetriever(ids),
        sparse=FakeRetriever(ids),
        chunk_store=FakeChunkStore(texts, kinds),
        config=RetrievalConfig(use_reranker=True, **config_kwargs),
        metadata_db=FakeMetadataDB(),
        reranker=ScriptedReranker(scores),
    )


def _search(service, top_k=5, gate=True):
    """Ask opts into the gate; Search does not (gate=False)."""
    return service.search(
        Query(
            text="what is the employee security code?",
            top_k=top_k,
            apply_relevance_gate=gate,
        )
    )


def test_only_relevant_passages_reach_the_caller():
    """The observed bug: one relevant document, four unrelated PDF pages."""
    results = _search(_service({1: 7.7, 2: -8.0, 3: -9.1, 4: -7.4, 5: -6.2}))

    assert [r.vector_id for r in results] == [1]
    assert len(results) == 1, "top_k must be a maximum, not a quota"


def test_multiple_genuinely_relevant_passages_all_survive():
    """The gate must not collapse every query to a single result -- that would
    trade one failure mode for a worse one."""
    results = _search(_service({1: 5.6, 2: 5.2, 3: 2.9, 4: -6.0, 5: -7.1}))

    assert [r.vector_id for r in results] == [1, 2, 3]


def test_no_relevant_passage_returns_empty_so_ask_refuses_deterministically():
    """AnswerService refuses outright on an empty result set -- no LLM call, no
    tokens, and a refusal that a persuasive passage cannot argue its way out
    of. Handing over the least-bad passage instead would make refusal depend on
    the model choosing to refuse."""
    assert _search(_service({1: -6.0, 2: -7.2, 3: -9.9})) == []


def test_rank_is_renumbered_contiguously_after_filtering():
    """Rank is displayed; "[1] [3] [4]" after filtering reads as a bug."""
    results = _search(_service({1: 6.0, 2: -8.0, 3: 4.0, 4: -7.0, 5: 1.0}))

    assert [r.rank for r in results] == [1, 2, 3]
    assert [r.vector_id for r in results] == [1, 3, 5]


def test_keyword_queries_are_not_wiped_out():
    """The regression that made the first version unusable.

    A bare keyword scores far lower than the same intent phrased as a question
    -- the cross-encoder was trained on question/passage pairs. Measured on the
    real corpus, the correct document scored -1.70 for "security" and +9.43 for
    "employee security code". A floor at 0.0 therefore returned nothing at all
    for anyone who types keywords, which is what "Ask shows nothing" looked
    like from the outside.
    """
    results = _search(_service({1: -1.70, 2: -4.10, 3: -4.55}))

    assert [r.vector_id for r in results] == [1], (
        "the best keyword match must survive even though it scores below zero"
    )


def test_image_captions_get_their_own_more_permissive_floor():
    """Real failure, measured live: a chat asking about "the kittens" (an
    image caption: "Five kittens sitting in a wicker basket") was condensed
    by AnswerService's follow-up rewriter into "What about the image of
    kittens mentioned in the context?" -- against that text, the caption
    scored -6.48 on the real cross-encoder, under the shared -4.0 floor,
    while a genuinely unrelated text passage in the same pool scored -7.34.
    The image-specific floor (image_min_relevance) must let the caption
    through while a text passage at the identical score still gets caught by
    the shared min_relevance floor.
    """
    results = _search(
        _service(
            {1: -6.48, 2: -7.34},
            kinds={1: "image", 2: "text"},
        )
    )
    assert [r.vector_id for r in results] == [1]


def test_a_text_passage_at_an_image_caption_score_is_still_gated():
    """The floor split must not accidentally loosen text filtering -- a text
    passage scoring the same as the kept caption above is still excluded."""
    results = _search(_service({1: -6.48}, kinds={1: "text"}))
    assert results == []


def test_search_is_never_gated():
    """Search is keyword browsing: someone typing a word wants to see what
    matches. Filtering there makes the app look broken, and an irrelevant row
    costs nothing -- unlike an irrelevant passage in a prompt."""
    service = _service({1: 7.7, 2: -8.0, 3: -9.1})
    assert len(_search(service, gate=False)) == 3
    assert len(_search(service, gate=True)) == 1


def test_the_margin_adapts_to_the_query_instead_of_assuming_a_scale():
    """A clear winner collapses the tail; a flat field keeps its members. The
    same fixed floor cannot do both, which is why there are two rules."""
    winner = _search(_service({1: 9.4, 2: -9.1, 3: -9.2}))
    assert [r.vector_id for r in winner] == [1]

    flat = _search(_service({1: 2.9, 2: 2.3, 3: 1.4, 4: 0.6}))
    assert len(flat) == 4


def test_threshold_is_configurable():
    strict = _service({1: 3.0, 2: 1.0, 3: 0.5}, min_relevance=2.0)
    assert [r.vector_id for r in _search(strict)] == [1]


def test_top_k_still_caps_the_result_count():
    """The gate removes irrelevant passages; it must not raise the ceiling."""
    results = _search(_service({i: 9.0 for i in range(1, 9)}), top_k=3)
    assert len(results) == 3


def test_without_a_reranker_nothing_is_gated():
    """No cross-encoder means no calibrated score to threshold on, so the old
    behaviour stands rather than guessing from RRF values -- which is what a
    machine that cannot download the model falls back to."""
    ids = [1, 2, 3]
    service = HybridSearchService(
        dense=FakeRetriever(ids),
        sparse=FakeRetriever(ids),
        chunk_store=FakeChunkStore({i: f"passage {i}" for i in ids}),
        config=RetrievalConfig(use_reranker=False),
        metadata_db=FakeMetadataDB(),
        reranker=None,
    )
    assert len(_search(service)) == 3


# ── The UI figure ─────────────────────────────────────────────────────────


def test_relevance_is_reported_only_when_something_measured_it():
    """An RRF score normalised against the result set's own maximum makes the
    top hit "100%" by definition -- which is how an unrelated PDF displayed at
    100% while the document that answered the question showed 53%."""
    from omnifile.modules.retrieval.domain.relevance import relevance_of

    fusion_only = SearchResult(
        vector_id=1, job_id="j", chunk_index=0, text="t", score=0.0328, rank=1
    )
    assert relevance_of(fusion_only) is None, "an RRF score is not a relevance"

    judged = SearchResult(
        vector_id=1, job_id="j", chunk_index=0, text="t", score=7.68, rank=1,
        retrieval_score=0.0328,
    )
    assert relevance_of(judged) > 0.99


@pytest.mark.parametrize(
    "logit,expected",
    [(0.0, 0.5), (7.68, 1.0), (-8.0, 0.0)],
)
def test_relevance_maps_the_decision_boundary_to_the_middle(logit, expected):
    """sigmoid(0) = 0.5 puts the model's own "undecided" at 50%, so the number
    a user reads lines up with the threshold the gate applies."""
    from omnifile.modules.retrieval.domain.relevance import relevance_of

    result = SearchResult(
        vector_id=1, job_id="j", chunk_index=0, text="t", score=logit, rank=1,
        retrieval_score=0.01,
    )
    assert relevance_of(result) == pytest.approx(expected, abs=0.01)
