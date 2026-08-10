"""Generation layer: real components, a fake LLM (no network, no API key).

The LLMClient port lets us drive the whole AnswerService against a scripted
fake -- the same substitution pattern as InMemoryChunkStore in test_retrieval.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

from omnifile.modules.generation.application.answer_service import AnswerService
from omnifile.modules.generation.application.context_builder import ContextBuilder
from omnifile.modules.generation.application.prompt_builder import PromptBuilder
from omnifile.modules.generation.contracts.llm_client import LLMClient
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.retrieval.contracts.search_interface import ISearchService
from omnifile.modules.shared.schemas import (
    Answer,
    BasicMetadata,
    Delta,
    LLMCapabilities,
    MetadataRecord,
    Query,
    Role,
    SearchResult,
    TextContent,
)


# ── Fakes (real implementations of the ports, not mocks) ──────────────────


class FakeLLM(LLMClient):
    """Echoes a scripted answer; records the messages it was given."""

    def __init__(self, scripted: str, max_context: int = 6000) -> None:
        self._scripted = scripted
        self._max_context = max_context
        self.seen_messages = None

    @property
    def capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(max_context=self._max_context)

    def generate(self, messages) -> Answer:
        self.seen_messages = messages
        return Answer(text=self._scripted, finish_reason="stop",
                      prompt_tokens=10, completion_tokens=5)

    def stream(self, messages) -> Iterator[Delta]:
        self.seen_messages = messages
        for word in self._scripted.split(" "):
            yield Delta(text=word + " ")


class FakeSearch(ISearchService):
    def __init__(self, results: list[SearchResult]) -> None:
        self._results = results
        self.last_query: Query | None = None

    def search(self, query: Query) -> list[SearchResult]:
        self.last_query = query
        return list(self._results)

    def refresh(self) -> None:
        return None


class FakeMetadataDB(MetadataDB):
    def __init__(self, paths: dict[str, str]) -> None:
        self._paths = paths

    def upsert_basic(self, job_id, metadata) -> None: ...
    def upsert_inferred(self, job_id, metadata) -> None: ...
    def exists(self, job_id: str) -> bool:
        return job_id in self._paths

    def delete_by_job_id(self, job_id: str) -> bool:
        return self._paths.pop(job_id, None) is not None

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        from pathlib import Path

        if job_id not in self._paths:
            return None
        basic = BasicMetadata(
            path=Path(self._paths[job_id]), name=None, extension=None,
            size_bytes=None, created_at=None, last_modified=None,
        )
        return MetadataRecord(job_id=job_id, basic=basic, inferred=None,
                              created_at=None, updated_at=None)

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return [job_id for job_id, path in self._paths.items() if path.startswith(prefix)]


def _result(vector_id: int, job_id: str, text: str, rank: int,
            page: int | None = None) -> SearchResult:
    return SearchResult(vector_id=vector_id, job_id=job_id, chunk_index=0,
                        text=text, score=1.0 / rank, rank=rank, page_number=page)


CORPUS = [
    _result(1, "job-a", "The retrieval engine ranks documents by meaning.", 1, page=2),
    _result(2, "job-b", "Invoice INV-2024 is due in thirty days.", 2, page=1),
]


def _service(scripted: str) -> tuple[AnswerService, FakeLLM]:
    llm = FakeLLM(scripted)
    service = AnswerService(
        search_service=FakeSearch(CORPUS),
        llm_client=llm,
        metadata_db=FakeMetadataDB({"job-a": "/docs/engine.md", "job-b": "/docs/inv.txt"}),
    )
    return service, llm


# ── ContextBuilder ────────────────────────────────────────────────────────


def test_context_builder_labels_chunks_and_maps_sources():
    built = ContextBuilder(LLMCapabilities(max_context=6000)).build(CORPUS)
    assert [b.text for b in built.blocks] == [
        "[1] The retrieval engine ranks documents by meaning.",
        "[2] Invoice INV-2024 is due in thirty days.",
    ]
    assert built.sources["1"].job_id == "job-a"
    assert built.sources["2"].job_id == "job-b"


def test_context_builder_enforces_the_token_budget():
    # A budget that fits only the first chunk drops the rest (not truncated).
    built = ContextBuilder(LLMCapabilities(max_context=12)).build(CORPUS)
    assert len(built.blocks) == 1
    assert "1" in built.sources and "2" not in built.sources


def test_context_builder_keeps_at_least_one_chunk():
    built = ContextBuilder(LLMCapabilities(max_context=1)).build(CORPUS)
    assert len(built.blocks) == 1


# ── PromptBuilder ─────────────────────────────────────────────────────────


def test_prompt_builder_puts_system_first_and_frames_the_question():
    blocks = [TextContent(text="[1] some passage")]
    messages = PromptBuilder().build("What is X?", blocks)
    assert messages[0].role == Role.SYSTEM
    assert "ONLY" in messages[0].content[0].text  # grounding instruction
    assert messages[1].role == Role.USER
    # The question is fenced rather than prefixed with "Question:" so the model
    # can tell it apart from the untrusted passages above it (see
    # test_prompt_injection.py for the trust-boundary tests themselves).
    user_text = "\n".join(b.text for b in messages[1].content)
    assert "<user_question>" in user_text
    assert "What is X?" in user_text


# ── AnswerService: citations ──────────────────────────────────────────────


def test_answer_resolves_cited_markers_to_sources():
    service, _ = _service("The engine ranks by meaning [1].")
    answer = service.answer("How does ranking work?")

    assert answer.text == "The engine ranks by meaning [1]."
    assert len(answer.citations) == 1
    cite = answer.citations[0]
    assert cite.marker == "1"
    assert cite.job_id == "job-a"
    # Compare as paths: str(Path(...)) uses the OS separator (\ on Windows).
    assert Path(cite.path) == Path("/docs/engine.md")
    assert cite.page_number == 2
    assert answer.prompt_tokens == 10


def test_answer_ignores_invented_markers():
    # [9] was never in the context -> not turned into a citation.
    service, _ = _service("Answer citing a made-up source [9].")
    answer = service.answer("q")
    assert answer.citations == []


def test_answer_with_no_markers_yields_no_citations():
    service, _ = _service("A confident answer with no citations at all.")
    answer = service.answer("q")
    assert answer.citations == []
    assert answer.text.startswith("A confident")


def test_duplicate_markers_are_deduplicated():
    service, _ = _service("First [1]. Again [1]. Also [2].")
    answer = service.answer("q")
    assert [c.marker for c in answer.citations] == ["1", "2"]


# ── AnswerService: empty-context refusal ──────────────────────────────────


def test_empty_retrieval_refuses_without_calling_the_llm():
    llm = FakeLLM("SHOULD NOT BE USED")
    service = AnswerService(
        search_service=FakeSearch([]),
        llm_client=llm,
        metadata_db=FakeMetadataDB({}),
    )
    answer = service.answer("anything")

    assert answer.finish_reason == "no_context"
    assert "don't know" in answer.text
    assert answer.citations == []
    assert llm.seen_messages is None  # the LLM was never called


# ── AnswerService: streaming ──────────────────────────────────────────────


def test_stream_yields_deltas_then_resolves_the_final_answer():
    service, _ = _service("Ranked by meaning [1].")
    streamed = service.stream("q")

    collected = "".join(delta.text for delta in streamed)
    assert "Ranked by meaning" in collected
    # After the stream is exhausted, the final Answer (with citations) is ready.
    assert streamed.answer is not None
    assert [c.marker for c in streamed.answer.citations] == ["1"]


def test_stream_on_empty_retrieval_emits_the_refusal():
    service = AnswerService(
        search_service=FakeSearch([]),
        llm_client=FakeLLM("unused"),
        metadata_db=FakeMetadataDB({}),
    )
    streamed = service.stream("q")
    text = "".join(d.text for d in streamed)
    assert "don't know" in text
    assert streamed.answer.finish_reason == "no_context"


# ── AnswerService: retrieval wiring ───────────────────────────────────────


def test_top_k_is_forwarded_to_search():
    search = FakeSearch(CORPUS)
    service = AnswerService(search, FakeLLM("[1]"), FakeMetadataDB({"job-a": "/x"}))
    service.answer("q", top_k=7)
    assert search.last_query.top_k == 7
