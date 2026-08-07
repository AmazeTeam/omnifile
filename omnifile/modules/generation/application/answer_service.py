"""The answering orchestrator (public entry point of the generation layer).

Pipeline: retrieve -> build context (budgeted) -> build prompt -> LLM ->
resolve citations -> Answer. Owns the behaviours a component list doesn't
capture: refusing when retrieval is empty (never answer from parametric
knowledge), and resolving the model's [n] markers back to real document sources.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterator

from omnifile.modules.generation.application.context_builder import ContextBuilder
from omnifile.modules.generation.application.prompt_builder import PromptBuilder
from omnifile.modules.shared.schemas import Answer, Citation, Delta, Query

if TYPE_CHECKING:
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import SearchResult

# Matches the "[3]" citation markers the model is instructed to use.
_MARKER = re.compile(r"\[(\d+)\]")

_NO_CONTEXT = "I don't know based on the indexed documents."


@dataclass
class StreamedAnswer:
    """Iterate for live text deltas; read ``.answer`` once iteration finishes.

    Streaming yields text as it arrives, but citations can only be resolved from
    the complete answer -- so the final Answer (text + citations) is populated
    when the delta stream is exhausted.
    """

    _deltas: Iterator[Delta]
    _resolve: "callable"
    answer: Answer | None = None

    def __iter__(self) -> Iterator[Delta]:
        parts: list[str] = []
        for delta in self._deltas:
            parts.append(delta.text)
            yield delta
        text = "".join(parts)
        self.answer = self._resolve(text)


class AnswerService:
    def __init__(
        self,
        search_service: "ISearchService",
        llm_client: "LLMClient",
        metadata_db: "MetadataDB",
    ) -> None:
        self._search = search_service
        self._llm = llm_client
        self._metadata_db = metadata_db
        self._prompt_builder = PromptBuilder()
        self._path_cache: dict[str, str | None] = {}

    def answer(self, question: str, top_k: int = 5) -> Answer:
        """Non-streaming: return the complete answer with resolved citations."""
        prep = self._prepare(question, top_k)
        if prep.refusal is not None:
            return prep.refusal

        llm_answer = self._llm.generate(prep.messages)
        return Answer(
            text=llm_answer.text,
            citations=self._resolve_citations(llm_answer.text, prep.sources),
            finish_reason=llm_answer.finish_reason,
            prompt_tokens=llm_answer.prompt_tokens,
            completion_tokens=llm_answer.completion_tokens,
        )

    def stream(self, question: str, top_k: int = 5) -> StreamedAnswer:
        """Streaming: iterate the result for text deltas, then read ``.answer``."""
        prep = self._prepare(question, top_k)
        if prep.refusal is not None:
            return StreamedAnswer(
                _deltas=iter([Delta(text=prep.refusal.text)]),
                _resolve=lambda _text: prep.refusal,
            )

        return StreamedAnswer(
            _deltas=self._llm.stream(prep.messages),
            _resolve=lambda text: Answer(
                text=text,
                citations=self._resolve_citations(text, prep.sources),
                finish_reason="stop",
            ),
        )

    # -- internals ---------------------------------------------------------

    def _prepare(self, question: str, top_k: int) -> "_Prepared":
        results = self._search.search(Query(text=question, top_k=top_k))
        if not results:
            # No context -> refuse rather than hallucinate. No LLM call is made.
            return _Prepared(
                refusal=Answer(text=_NO_CONTEXT, finish_reason="no_context")
            )

        built = ContextBuilder(self._llm.capabilities).build(results)
        messages = self._prompt_builder.build(question, built.blocks)
        return _Prepared(messages=messages, sources=built.sources)

    def _resolve_citations(
        self, text: str, sources: dict[str, "SearchResult"]
    ) -> list[Citation]:
        """Map the [n] markers the model actually used back to document sources.

        Degrades gracefully: a marker the model invents (not in ``sources``) is
        ignored, and a model that emits no markers simply yields no citations --
        never an error. Open models follow the citation instruction less
        reliably than frontier models, so this must not be load-bearing.
        """
        citations: list[Citation] = []
        seen: set[str] = set()
        for marker in _MARKER.findall(text):
            if marker in seen or marker not in sources:
                continue
            seen.add(marker)
            result = sources[marker]
            citations.append(
                Citation(
                    marker=marker,
                    vector_id=result.vector_id,
                    job_id=result.job_id,
                    path=self._path_for(result.job_id),
                    page_number=result.page_number,
                    section_title=result.section_title,
                    source_kind=result.source_kind,
                    image_index=result.image_index,
                    score=result.score,
                )
            )
        return citations

    def _path_for(self, job_id: str) -> str | None:
        if job_id not in self._path_cache:
            record = self._metadata_db.get_by_job_id(job_id)
            path = record.basic.path if record and record.basic else None
            self._path_cache[job_id] = str(path) if path else None
        return self._path_cache[job_id]


@dataclass
class _Prepared:
    messages: list = field(default_factory=list)
    sources: dict = field(default_factory=dict)
    refusal: Answer | None = None
