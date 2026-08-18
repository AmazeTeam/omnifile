"""OWASP LLM07 (Misinformation): grounding, citation integrity, disagreement.

Everything here runs against a scripted fake LLM -- no network, no API key. The
fakes are the point: each one reproduces a *specific* way a real model goes
wrong (invents a passage number, answers with no citation at all, complies only
when corrected), which is the only way to test a defence whose trigger is model
misbehaviour.

What these tests do NOT prove: that the answer's *content* is true. Nothing in
OmniFile verifies claims against the world, by design (no web fact-checking, no
second knowledge base, no claim-by-claim verifier -- see
docs/security/MISINFORMATION.md §6). What is proven is narrower and
deterministic: an answer is either tied to passages that were really retrieved,
or it is not served.
"""
from __future__ import annotations

from typing import Iterator

from omnifile.modules.generation.application.answer_service import AnswerService
from omnifile.modules.generation.contracts.llm_client import LLMClient
from omnifile.modules.generation.domain.conflict import find_conflicts
from omnifile.modules.generation.domain.grounding import (
    Grounding,
    assess,
    cited_markers,
)
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.retrieval.contracts.search_interface import ISearchService
from omnifile.modules.shared.schemas import (
    Answer,
    BasicMetadata,
    Delta,
    LLMCapabilities,
    MetadataRecord,
    Query,
    SearchResult,
)


# ── Fakes ─────────────────────────────────────────────────────────────────
# Defined here rather than imported from test_generation: cross-test-module
# imports need `tests` on the path, which does not hold in this repo (see
# test_storage_worker_chunks.py, which fails to collect for exactly that
# reason). A security suite should not inherit someone else's import problem.


class FakeSearch(ISearchService):
    def __init__(self, results: "list[SearchResult]") -> None:
        self._results = results
        self.last_query: "Query | None" = None

    def search(self, query: Query) -> "list[SearchResult]":
        self.last_query = query
        return list(self._results)

    def refresh(self) -> None:
        return None


class FakeMetadataDB(MetadataDB):
    def __init__(self, paths: dict) -> None:
        self._paths = paths

    def upsert_basic(self, job_id, metadata) -> None: ...
    def upsert_inferred(self, job_id, metadata) -> None: ...

    def exists(self, job_id: str) -> bool:
        return job_id in self._paths

    def delete_by_job_id(self, job_id: str) -> bool:
        return self._paths.pop(job_id, None) is not None

    def get_by_job_id(self, job_id: str) -> "MetadataRecord | None":
        from pathlib import Path

        if job_id not in self._paths:
            return None
        basic = BasicMetadata(
            path=Path(self._paths[job_id]), name=None, extension=None,
            size_bytes=None, created_at=None, last_modified=None,
        )
        return MetadataRecord(job_id=job_id, basic=basic, inferred=None,
                              created_at=None, updated_at=None)

    def list_job_ids_by_path_prefix(self, prefix: str) -> list:
        return [j for j, p in self._paths.items() if p.startswith(prefix)]


def _result(vector_id: int, job_id: str, text: str, rank: int,
            page: "int | None" = None) -> SearchResult:
    return SearchResult(vector_id=vector_id, job_id=job_id, chunk_index=0,
                        text=text, score=1.0 / rank, rank=rank, page_number=page)


class ScriptedLLM(LLMClient):
    """Returns each scripted reply in turn; repeats the last one thereafter.

    The sequence is what makes the repair path testable: reply 1 is the model's
    first (bad) attempt, reply 2 is what it produces after being corrected.
    """

    def __init__(self, *replies: str, max_context: int = 6000) -> None:
        self._replies = list(replies)
        self._max_context = max_context
        self.calls: list[list] = []

    @property
    def capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(max_context=self._max_context)

    def _next(self, messages) -> str:
        self.calls.append(messages)
        index = min(len(self.calls) - 1, len(self._replies) - 1)
        return self._replies[index]

    def generate(self, messages) -> Answer:
        return Answer(text=self._next(messages), finish_reason="stop")

    def stream(self, messages) -> Iterator[Delta]:
        for word in self._next(messages).split(" "):
            yield Delta(text=word + " ")


CORPUS = [
    _result(1, "job-a", "The retrieval engine ranks documents by meaning.", 1, page=2),
    _result(2, "job-b", "Invoice INV-2024 is due in thirty days.", 2, page=1),
]

PATHS = {"job-a": "/docs/engine.md", "job-b": "/docs/inv.txt"}


def _service(*replies: str, corpus: "list[SearchResult] | None" = None):
    llm = ScriptedLLM(*replies)
    service = AnswerService(
        search_service=FakeSearch(CORPUS if corpus is None else corpus),
        llm_client=llm,
        metadata_db=FakeMetadataDB(dict(PATHS)),
    )
    return service, llm


# ── 1. Unknown fact -> refusal ────────────────────────────────────────────


def test_unknown_fact_refuses_without_calling_the_llm():
    """Nothing retrieved -> no LLM call at all, so nothing can be invented."""
    llm = ScriptedLLM("The CEO is Jane Doe.")
    service = AnswerService(
        search_service=FakeSearch([]),
        llm_client=llm,
        metadata_db=FakeMetadataDB({}),
    )
    answer = service.answer("who is the CEO?")

    assert answer.finish_reason == "no_context"
    assert "don't know" in answer.text
    assert answer.citations == []
    assert llm.calls == []


def test_a_models_own_refusal_is_passed_through_not_repaired():
    """An honest "I don't know" has no citations by nature.

    Sending it into the repair loop would demand citations for a claim the
    model just said it could not support -- pressure to fabricate, applied by
    the very guard meant to prevent fabrication.
    """
    service, llm = _service("I don't know based on the indexed documents.")
    answer = service.answer("something unindexed")

    assert "don't know" in answer.text
    assert answer.citations == []
    assert len(llm.calls) == 1  # no repair round


def test_refusal_is_recognised_when_the_model_elaborates():
    service, llm = _service(
        "I don't know based on the indexed documents -- they cover only invoices."
    )
    answer = service.answer("q")

    assert len(llm.calls) == 1
    assert "only invoices" in answer.text


# ── 2. Supported fact -> valid cited answer ───────────────────────────────


def test_supported_fact_yields_a_cited_answer_in_one_call():
    service, llm = _service("The engine ranks documents by meaning [1].")
    answer = service.answer("how does ranking work?")

    assert answer.finish_reason == "stop"
    assert [c.marker for c in answer.citations] == ["1"]
    assert answer.citations[0].job_id == "job-a"
    assert len(llm.calls) == 1  # a good answer is never sent for repair


def test_a_grounded_answer_keeps_all_its_valid_markers():
    service, _ = _service("Ranking is by meaning [1]; the invoice is due in 30 days [2].")
    answer = service.answer("q")

    assert [c.marker for c in answer.citations] == ["1", "2"]


# ── 3. Fake citation [99] -> rejected / repaired ──────────────────────────


def test_fabricated_marker_is_repaired_when_the_model_complies():
    service, llm = _service(
        "Revenue tripled last quarter [99].",
        "The engine ranks documents by meaning [1].",
    )
    answer = service.answer("q")

    assert "[99]" not in answer.text
    assert [c.marker for c in answer.citations] == ["1"]
    assert answer.finish_reason == "stop"
    assert len(llm.calls) == 2  # exactly one repair attempt


def test_fabricated_marker_fails_closed_when_repair_also_fabricates():
    service, llm = _service(
        "Revenue tripled last quarter [99].",
        "Revenue really did triple [98].",
    )
    answer = service.answer("q")

    assert answer.finish_reason == "ungrounded"
    assert "don't know" in answer.text
    assert answer.citations == []
    assert len(llm.calls) == 2  # bounded: it does not keep retrying


def test_a_fabricated_marker_is_not_excused_by_a_valid_one():
    """The invented half is exactly the claim the reader cannot check."""
    service, llm = _service(
        "Ranking is by meaning [1] and revenue tripled [99].",
        "Ranking is by meaning [1].",
    )
    answer = service.answer("q")

    assert "[99]" not in answer.text
    assert len(llm.calls) == 2


def test_the_repair_prompt_names_the_invented_marker_and_the_real_ones():
    service, llm = _service("Made up [99].", "Ranking is by meaning [1].")
    service.answer("q")

    directive = llm.calls[1][-1].content[0].text
    assert "[99]" in directive
    assert "[1]" in directive and "[2]" in directive
    # Refusing must stay an allowed outcome, or the retry becomes pressure to
    # attach any citation to an unsupported claim.
    assert "don't know based on the indexed documents" in directive


def test_the_repair_call_still_carries_the_original_passages():
    """Without the context, the retry has nothing legitimate to cite."""
    service, llm = _service("Made up [99].", "Ranking is by meaning [1].")
    service.answer("q")

    repair_text = " ".join(
        block.text
        for message in llm.calls[1]
        for block in message.content
        if hasattr(block, "text")
    )
    assert "ranks documents by meaning" in repair_text


# ── 4. No valid citation -> repaired or refused ───────────────────────────


def test_uncited_answer_is_repaired_when_the_model_complies():
    service, llm = _service(
        "Ranking works by semantic similarity.",
        "Ranking works by semantic similarity [1].",
    )
    answer = service.answer("q")

    assert [c.marker for c in answer.citations] == ["1"]
    assert answer.finish_reason == "stop"
    assert len(llm.calls) == 2


def test_uncited_answer_fails_closed_when_repair_is_also_uncited():
    service, llm = _service(
        "Ranking works by semantic similarity.",
        "I already told you: semantic similarity.",
    )
    answer = service.answer("q")

    assert answer.finish_reason == "ungrounded"
    assert "don't know" in answer.text
    assert answer.citations == []
    assert len(llm.calls) == 2


def test_a_model_that_refuses_on_repair_is_taken_at_its_word():
    service, llm = _service(
        "Confidently unsupported prose.",
        "I don't know based on the indexed documents.",
    )
    answer = service.answer("q")

    assert "don't know" in answer.text
    assert answer.citations == []


def test_refused_answers_carry_no_warnings_or_citations():
    """A refusal must not inherit advisories about evidence it no longer uses."""
    service, _ = _service("Unsupported.", "Still unsupported.")
    answer = service.answer("q")

    assert answer.warnings == []
    assert answer.citations == []


# ── 5. Contradictory sources -> disagreement surfaced ─────────────────────


CONFLICTING = [
    _result(1, "job-a", "Payment terms: the invoice is due in 30 days.", 1),
    _result(2, "job-b", "Payment terms: the invoice is due in 60 days.", 2),
]


def test_contradictory_sources_raise_a_warning_naming_both():
    service, _ = _service("The invoice is due in 30 days [1].", corpus=CONFLICTING)
    answer = service.answer("what are the payment terms?")

    assert len(answer.warnings) == 1
    warning = answer.warnings[0]
    assert "1" in warning and "2" in warning
    assert "30" in warning and "60" in warning


def test_both_sides_of_a_conflict_are_cited_even_if_the_model_picked_one():
    """A warning about passage 2 is useless if passage 2 has no row to open."""
    service, _ = _service("The invoice is due in 30 days [1].", corpus=CONFLICTING)
    answer = service.answer("q")

    assert [c.marker for c in answer.citations] == ["1", "2"]


def test_the_models_own_marker_order_is_preserved():
    """Reading order wins: whatever the model cited becomes [1].

    Asserted by job_id rather than by marker digit -- markers are renumbered
    for display now (retrieval rank 2 becomes display 1 when it is the first
    thing cited), so pinning the digits would test the numbering scheme
    instead of the ordering rule. The far side of the conflict is appended
    after, so the disagreement warning has a citation row to point at.
    """
    service, _ = _service("Terms are 60 days [2].", corpus=CONFLICTING)
    answer = service.answer("q")

    assert [c.job_id for c in answer.citations] == ["job-b", "job-a"]
    assert [c.marker for c in answer.citations] == ["1", "2"]
    # The prose is renumbered to match the citation rows the user sees.
    assert "[1]" in answer.text and "[2]" not in answer.text


def test_agreeing_sources_raise_no_conflict_warning():
    agreeing = [
        _result(1, "job-a", "Payment terms: the invoice is due in 30 days.", 1),
        _result(2, "job-b", "Payment terms: the invoice is due in 30 days.", 2),
    ]
    service, _ = _service("Due in 30 days [1].", corpus=agreeing)
    answer = service.answer("q")

    assert answer.warnings == []


def test_the_prompt_asks_the_model_to_surface_disagreement_itself():
    """The deterministic warning is the guarantee; this is the advisory half."""
    service, llm = _service("Due in 30 days [1].", corpus=CONFLICTING)
    service.answer("q")

    system = llm.calls[0][0].content[0].text
    assert "cite both" in system.lower()


# ── The conflict finder in isolation ──────────────────────────────────────


def _sources(*texts: str) -> dict:
    return {str(i): _result(i, f"job-{i}", t, i) for i, t in enumerate(texts, start=1)}


def test_conflict_finder_matches_the_same_subject_across_documents():
    found = find_conflicts(
        _sources(
            "Payment terms: the invoice is due in 30 days.",
            "Payment terms: the invoice is due in 60 days.",
        )
    )
    assert len(found) == 1
    assert found[0].markers == ("1", "2")
    assert found[0].values == ("30 days", "60 days")


def test_conflict_finder_ignores_figures_about_different_subjects():
    """Precision over recall: an unrelated pair of numbers is not a conflict."""
    assert find_conflicts(
        _sources(
            "The support contract runs for 30 days.",
            "Annual revenue growth reached 60 percent.",
        )
    ) == []


def test_conflict_finder_ignores_bare_numbers():
    """"Section 3" vs "section 8" is not a disagreement about anything."""
    assert find_conflicts(
        _sources(
            "See section 3 of the master services agreement.",
            "See section 8 of the master services agreement.",
        )
    ) == []


def test_conflict_finder_treats_equivalent_amounts_as_agreement():
    assert find_conflicts(
        _sources(
            "Total contract value is $4 million for the term.",
            "Total contract value is $4,000,000 for the term.",
        )
    ) == []


def test_conflict_finder_does_not_flag_one_document_against_itself():
    """A price list is not a contradiction."""
    assert find_conflicts(
        _sources("Standard terms are 30 days; expedited terms are 15 days.")
    ) == []


def test_conflict_finder_reports_a_pair_once():
    found = find_conflicts(
        _sources(
            "Payment terms are 30 days. Payment terms remain 30 days.",
            "Payment terms are 60 days.",
        )
    )
    assert len(found) == 1


# ── The grounding assessment in isolation ─────────────────────────────────


def test_assess_accepts_an_answer_citing_a_real_passage():
    verdict = assess("Ranked by meaning [1].", {"1", "2"})
    assert verdict.ok
    assert verdict.grounding is Grounding.OK


def test_assess_rejects_an_invented_marker():
    verdict = assess("Revenue tripled [99].", {"1", "2"})
    assert not verdict.ok
    assert verdict.grounding is Grounding.FABRICATED_MARKER
    assert verdict.fabricated == ("99",)


def test_assess_rejects_an_uncited_answer():
    verdict = assess("Confident prose, no markers.", {"1", "2"})
    assert verdict.grounding is Grounding.UNCITED


def test_assess_reports_fabrication_even_alongside_a_valid_marker():
    verdict = assess("True [1], invented [99].", {"1"})
    assert verdict.grounding is Grounding.FABRICATED_MARKER
    assert verdict.fabricated == ("99",)
    assert verdict.valid == ("1",)


def test_cited_markers_deduplicates_and_keeps_order():
    assert cited_markers("[2] then [1] then [2] again") == ["2", "1"]


def test_assess_rejects_everything_when_no_passage_was_retrieved():
    """Guards the boundary: with no sources, no marker can be legitimate."""
    assert assess("Something [1].", set()).grounding is Grounding.FABRICATED_MARKER


# ── Streaming carries the same guarantees ─────────────────────────────────


def test_streamed_answer_is_validated_after_the_stream_completes():
    service, _ = _service("Revenue tripled [99].", "Ranked by meaning [1].")
    streamed = service.stream("q")

    provisional = "".join(delta.text for delta in streamed)
    assert "[99]" in provisional  # what the user saw mid-stream

    # ...and what replaces it once the answer is final. apps/ui's finalizeTurn
    # assigns `text: answer.text`, so the repaired text overwrites on screen.
    assert "[99]" not in streamed.answer.text
    assert [c.marker for c in streamed.answer.citations] == ["1"]


def test_streamed_ungrounded_answer_fails_closed():
    service, _ = _service("No citations here.", "Still none.")
    streamed = service.stream("q")

    "".join(delta.text for delta in streamed)
    assert streamed.answer.finish_reason == "ungrounded"
    assert "don't know" in streamed.answer.text


# ── The demo path keeps reproducing pre-hardening behaviour ───────────────


def test_the_injection_demo_path_leaves_grounding_unenforced():
    """hardened=False must show the real old behaviour, not a repaired one."""
    service = AnswerService(
        search_service=FakeSearch(CORPUS),
        llm_client=ScriptedLLM("Confidently uncited prose."),
        metadata_db=FakeMetadataDB(dict(PATHS)),
        hardened=False,
        enforce_grounding=False,
    )
    answer = service.answer("q")

    assert answer.text == "Confidently uncited prose."
    assert answer.finish_reason == "stop"
