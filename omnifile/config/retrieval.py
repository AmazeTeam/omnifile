"""Retrieval runtime configuration."""
from __future__ import annotations

from dataclasses import dataclass

from omnifile.modules.retrieval.domain.fusion import DEFAULT_RRF_K
from omnifile.modules.shared.schemas import SearchStrategy


@dataclass
class RetrievalConfig:
    """Tunables for the hybrid search service; never changes what it returns."""

    default_top_k: int = 10
    max_top_k: int = 100

    # User-facing Settings default: which retriever(s) a query with no
    # explicit strategy uses. GET /search already accepts `strategy` per
    # request (the frontend never sends one, so this is what actually
    # decides Search's behavior in practice); Ask's RagAnswerer reads the
    # same live field via the RetrievalConfig instance it's handed at
    # construction, so one setting covers both surfaces without either
    # needing its own copy.
    search_mode: SearchStrategy = SearchStrategy.HYBRID

    # Each retriever fetches top_k * candidate_multiplier so a document ranked
    # well by one retriever and just outside the other's cut still gets fused.
    candidate_multiplier: int = 4

    rrf_k: int = DEFAULT_RRF_K
    dense_weight: float = 1.0
    sparse_weight: float = 1.0

    # Cross-encoder reranking: off by default (extra latency + a second
    # model load), opt-in per RetrievalConfig instance -- see
    # retrieval/infrastructure/cross_encoder_reranker.py.
    use_reranker: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_batch_size: int = 32
    # How many fused candidates get resolved (real text fetched) and handed
    # to the reranker before truncating to top_k -- the reranker's job is
    # picking the best few out of a wider pool than top_k alone would see.
    rerank_candidates: int = 50

    # Minimum cross-encoder score for a passage to be shown or sent to the LLM.
    #
    # This is a relevance gate, not a similarity cutoff. RRF and cosine scores
    # are relative -- the best of five irrelevant passages still ranks first --
    # which is exactly how an unrelated PDF ended up at "100%" in Ask while the
    # document that actually answered the question sat at "53%". A
    # ms-marco cross-encoder instead scores each (query, passage) pair on its
    # own, so the number means something absolute: 0.0 is its decision
    # boundary.
    #
    # Set well BELOW that boundary on purpose. The model was trained on
    # question->passage pairs, so a bare keyword ("security") scores far
    # lower than the same intent phrased as a question -- measured on this
    # corpus, the correct document scored -1.70 for "security" and +9.43 for
    # "employee security code". A floor at 0.0 threw away correct results
    # for anyone who types keywords. This floor only catches passages that
    # are unambiguously unrelated; the margin below does the real work.
    #
    # Only applied when a reranker is active; without one there is no
    # calibrated score to threshold on and filtering would be guesswork.
    min_relevance: float = -4.0

    # Same reasoning as min_relevance, but for image-sourced passages
    # (SearchResult.source_kind == "image") specifically -- see _floor_for.
    #
    # A short, single-sentence VLM caption ("Five kittens sitting in a
    # wicker basket") scores noticeably lower against ms-marco-MiniLM-L-6-v2
    # than a prose passage does, even when it is the correct passage --
    # measured live on a real chat asking about "the kittens" (condensed by
    # AnswerService's follow-up rewriter into "What about the image of
    # kittens mentioned in the context?"): the caption scored -6.48, well
    # under the shared -4.0 floor, while a genuinely unrelated passage in the
    # same pool scored -7.34.
    #
    # This is a SEPARATE floor, not a lowered min_relevance, deliberately:
    # widening min_relevance itself to -6.5 was tried first and reverted --
    # it let text passages back in that test_keyword_queries_are_not_wiped_out
    # and test_no_relevant_passage_returns_empty_so_ask_refuses_deterministically
    # exist specifically to keep out (measured -4.10/-4.55 "not quite the
    # answer" passages, and a -6.0 "nothing relevant" case). Image captions
    # and prose passages score on different scales against this cross-encoder
    # for the same reason a bare keyword and a full question do (see
    # min_relevance's own docstring) -- one floor cannot serve both without
    # either starving image content or losing the precision the -4.0 floor
    # was tuned to provide for everything else.
    image_min_relevance: float = -7.0

    # Drop anything this far below the best passage. The absolute floor
    # alone cannot separate "one clear winner plus noise" from "several
    # genuinely relevant passages": in the observed failure the winner
    # scored +7.7 and the noise -6 to -9, a gap no floor needs to guess at.
    # Measured relative to the best score, so it adapts to query phrasing
    # instead of assuming every query is question-shaped.
    relevance_margin: float = 6.0

    # When nothing clears the gate, return nothing. AnswerService already
    # refuses outright on an empty result set -- no LLM call, no tokens, and a
    # refusal that cannot be argued out of by a persuasive passage. Handing the
    # model the single least-bad passage instead would make the refusal depend
    # on the model choosing to refuse, which is exactly the weaker guarantee
    # this gate exists to replace.
