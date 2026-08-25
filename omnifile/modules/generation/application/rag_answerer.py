"""RagAnswerer: the RAG pipeline itself, decoupled from chat persistence.

Extracted out of AnswerService so it has exactly one reason to exist --
"answer this question from the indexed documents, given some already-resolved
conversation history" -- and no dependency on ChatStore or a chat_id.
AnswerService.answer()/.stream() still delegate here for the existing /ask
behaviour; SearchTool (modules/agentic/tools/search_tool.py) is the other,
new caller: the chat agent calls it only when the model decides a question
needs retrieval, passing whatever history it already resolved for the turn.

Grounding/citation validation, conflict detection and injection warnings all
live here, applied per call -- exactly the properties AnswerService already
had, just scoped to one retrieval instead of assumed for every turn. See
docs/agentic/chat_agent_plan.md §4 for why this split exists.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from omnifile.modules.generation.application.context_builder import ContextBuilder
from omnifile.modules.generation.application.prompt_builder import PromptBuilder
from omnifile.modules.generation.application.query_condenser import QueryCondenser
from omnifile.modules.generation.domain.conflict import find_conflicts
from omnifile.modules.generation.domain.grounding import (
    UNGROUNDED_REFUSAL,
    assess,
    repair_directive,
)
from omnifile.modules.generation.domain.injection import sanitize_untrusted_text
from omnifile.modules.retrieval.domain.relevance import relevance_of
from omnifile.modules.shared.schemas import (
    Answer,
    Citation,
    Delta,
    Message,
    Query,
    Role,
    TextContent,
)

if TYPE_CHECKING:
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import FilterClause, SearchResult

_MARKER = re.compile(r"\[(\d+)\]")

_NO_CONTEXT = UNGROUNDED_REFUSAL


@dataclass
class RetrievedPassages:
    """The retrieval half of the pipeline, with no LLM answer generated yet.

    This is what SearchTool (modules/agentic/tools/search_tool.py) uses: it
    needs the passages and the source map, not a synthesized/grounded answer
    -- synthesis and grounding happen once, on the chat agent's own final
    text, against the pooled sources from every search call in the turn (see
    docs/agentic/chat_agent_plan.md §4).

    ``markers`` are local to this one call ("1".."n" over its own results) --
    a caller merging several calls' sources into one pool must re-key them to
    stay globally unique first.
    """

    refusal: "Answer | None"
    text: str                              # passages rendered "[n] ...", ready to hand to an LLM
    sources: "dict[str, SearchResult]"     # local marker -> SearchResult
    conflicts: list
    injection_warnings: list[str]


@dataclass
class StreamedAnswer:
    _deltas: Iterator[Delta]
    _resolve: "callable"
    answer: Answer | None = None

    def __iter__(self) -> Iterator[Delta]:
        parts: list[str] = []
        for delta in self._deltas:
            parts.append(delta.text)
            yield delta
        self.answer = self._resolve("".join(parts))


class RagAnswerer:
    """One retrieval-grounded answer per call. No chat state of its own --
    ``history`` is whatever the caller already resolved (from ChatStore, or
    from a chat agent's in-flight turn)."""

    def __init__(
        self,
        search_service: "ISearchService",
        llm_client: "LLMClient",
        metadata_db: "MetadataDB",
        hardened: bool = True,
        enforce_grounding: bool = True,
        retrieval_config: "RetrievalConfig | None" = None,
    ) -> None:
        self._search = search_service
        self._llm = llm_client
        self._metadata_db = metadata_db
        self._hardened = hardened
        self._enforce_grounding = enforce_grounding
        # Held by reference, not copied -- the same live object Settings
        # mutates in place (see apps/api/routes/settings.py's `defaultTopK`
        # pattern), so a search_mode change reaches the next Ask with no
        # rebuild, exactly like it already reaches the next GET /search.
        self._retrieval_config = retrieval_config
        self._prompt_builder = PromptBuilder(hardened=hardened)
        self._condenser = QueryCondenser(llm_client)
        self._path_cache: dict[str, str | None] = {}

    # -- public ------------------------------------------------------------

    def answer(
        self,
        question: str,
        top_k: int = 5,
        history: list[Message] | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> Answer:
        """``scope_job_ids``, when given, restricts this to only those job_ids.
        Empty retrieval already refuses unconditionally (see _prepare); a
        scope just changes the refusal wording."""
        prep = self._prepare(question, top_k, history or [], scope_job_ids)
        if prep.refusal is not None:
            return prep.refusal

        llm_answer = self._llm.generate(prep.messages)
        return self._finalize(
            llm_answer.text,
            prep,
            fallback_finish_reason=llm_answer.finish_reason,
            prompt_tokens=llm_answer.prompt_tokens,
            completion_tokens=llm_answer.completion_tokens,
        )

    def stream(
        self,
        question: str,
        top_k: int = 5,
        history: list[Message] | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> StreamedAnswer:
        prep = self._prepare(question, top_k, history or [], scope_job_ids)
        if prep.refusal is not None:
            # A refusal is known in full synchronously -- no LLM call ran --
            # so ``answer`` is set immediately rather than only once the
            # caller drains the delta iterator. Callers that persist on
            # resolution (AnswerService) check ``streamed.answer is not None``
            # to persist a refusal right away instead of waiting on an
            # iteration that may never happen.
            return StreamedAnswer(
                _deltas=iter([Delta(text=prep.refusal.text)]),
                _resolve=lambda _text: prep.refusal,
                answer=prep.refusal,
            )

        def _resolve(text: str) -> Answer:
            return self._finalize(text, prep, fallback_finish_reason="stop")

        return StreamedAnswer(_deltas=self._llm.stream(prep.messages), _resolve=_resolve)

    # -- internals ---------------------------------------------------------

    def retrieve(
        self,
        question: str,
        top_k: int = 5,
        history: list[Message] | None = None,
        scope_job_ids: list[str] | None = None,
        filters: "list[FilterClause] | None" = None,
    ) -> RetrievedPassages:
        """Condense -> relevance-gated search -> build context. No LLM answer
        generation, no grounding validation -- the retrieval half only. Public
        because SearchTool calls it directly; ``_prepare`` (below) is the
        full-answer pipeline built on top of it.

        ``filters`` -- Search's extensible filter system (file type, size,
        dates, folder; see modules/retrieval/domain/filter_registry.py) --
        intersects with ``scope_job_ids`` in HybridSearchService exactly as
        it does for GET /search; passed straight through, not interpreted
        here."""
        history = history or []
        retrieval_query = self._condenser.condense(question, history)
        strategy = (
            self._retrieval_config.search_mode if self._retrieval_config is not None else None
        )
        results = self._search.search(
            Query(
                text=retrieval_query,
                top_k=top_k,
                # Query.strategy defaults to HYBRID on its own -- only pass an
                # explicit override when a RetrievalConfig is actually wired
                # in, so a caller (a test, most obviously) built without one
                # keeps today's behavior rather than silently depending on
                # this constructor arg.
                **({"strategy": strategy} if strategy is not None else {}),
                apply_relevance_gate=True,
                job_ids=scope_job_ids,
                filters=filters,
            )
        )
        if not results:
            # `is not None`, not a truthy check: an empty list is a REAL scope
            # (every attached file/folder turned out unindexed) and must still
            # get the scope-specific message, not silently fall through to
            # the generic "nothing is indexed at all" wording as if no scope
            # had been set (found live -- see also Query.job_ids, which
            # accepts [] as "scoped to nothing" rather than rejecting it).
            refusal_text = (
                self._scope_refusal_text(scope_job_ids) if scope_job_ids is not None else _NO_CONTEXT
            )
            return RetrievedPassages(
                refusal=Answer(text=refusal_text, finish_reason="no_context"),
                text="", sources={}, conflicts=[], injection_warnings=[],
            )

        built = ContextBuilder(self._llm.capabilities, hardened=self._hardened).build(results)
        return RetrievedPassages(
            refusal=None,
            text="\n\n".join(
                block.text for block in built.blocks if isinstance(block, TextContent)
            ),
            sources=built.sources,
            conflicts=find_conflicts(built.sources) if self._enforce_grounding else [],
            injection_warnings=self._injection_warnings(built.flagged, built.sources),
        )

    def _prepare(
        self,
        question: str,
        top_k: int,
        history: list[Message],
        scope_job_ids: list[str] | None = None,
    ) -> "_Prepared":
        retrieved = self.retrieve(question, top_k, history, scope_job_ids)
        if retrieved.refusal is not None:
            return _Prepared(refusal=retrieved.refusal)

        built_blocks = [TextContent(text=retrieved.text)] if retrieved.text else []
        messages = self._prompt_builder.build(
            question, built_blocks, history=history, scoped=bool(scope_job_ids)
        )
        return _Prepared(
            messages=messages,
            sources=retrieved.sources,
            conflicts=retrieved.conflicts,
            injection_warnings=retrieved.injection_warnings,
            no_context=False,
        )

    def _finalize(
        self,
        raw_text: str,
        prep: "_Prepared",
        fallback_finish_reason: str | None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
    ) -> Answer:
        text, refused = self._grounded_text(raw_text, prep)
        if refused:
            return Answer(
                text=text,
                citations=[],
                finish_reason="ungrounded",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                warnings=[],
            )

        display_text, citations, old_to_new = self._renumber_and_resolve(text, prep)
        return Answer(
            text=display_text,
            citations=citations,
            finish_reason="no_context" if prep.no_context else fallback_finish_reason,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            warnings=prep.injection_warnings
            + self._conflict_warnings(prep.conflicts, old_to_new),
        )

    # -- grounding ---------------------------------------------------------

    def _grounded_text(self, text: str, prep: "_Prepared") -> tuple[str, bool]:
        if not self._enforce_grounding:
            return text, False

        valid = set(prep.sources)
        verdict = assess(text, valid)
        if verdict.ok or self._is_refusal(text):
            return text, False

        repaired = self._llm.generate(
            [*prep.messages, *self._repair_messages(text, verdict, valid)]
        ).text
        if self._is_refusal(repaired):
            return repaired, True
        if assess(repaired, valid).ok:
            return repaired, False
        return UNGROUNDED_REFUSAL, True

    @staticmethod
    def _scope_refusal_text(scope_job_ids: list[str]) -> str:
        count = len(scope_job_ids)
        if count == 0:
            # A real, deliberate scope (the user attached something) that
            # resolved to zero indexed files -- distinct from "the attached
            # files don't answer this" below, which implies real content was
            # searched and came up short. The caller path that reaches this
            # with an empty list is exactly "every attachment is unindexed"
            # (see attachments-store.ts / use-ask.ts), so the honest message
            # is that nothing was indexed yet, not that it was searched and
            # insufficient.
            return "None of the attached files or folders are indexed yet, so there's nothing to answer from."
        noun, verb = ("file", "doesn't") if count == 1 else ("files", "don't")
        return f"The {count} attached {noun} {verb} contain enough information to answer this question."

    @staticmethod
    def _is_refusal(text: str) -> bool:
        return UNGROUNDED_REFUSAL.rstrip(".").lower() in text.lower()

    @staticmethod
    def _repair_messages(text: str, verdict, valid: set) -> list[Message]:
        return [
            Message(role=Role.ASSISTANT, content=[TextContent(text=sanitize_untrusted_text(text))]),
            Message(role=Role.USER, content=[TextContent(text=repair_directive(verdict, valid))]),
        ]

    # -- citations ---------------------------------------------------------

    def _renumber_and_resolve(
        self, text: str, prep: "_Prepared"
    ) -> tuple[str, list[Citation], dict[str, str]]:
        sources = prep.sources
        old_to_new: dict[str, str] = {}
        for marker in _MARKER.findall(text):
            if marker in sources and marker not in old_to_new:
                old_to_new[marker] = str(len(old_to_new) + 1)

        for conflict in prep.conflicts:
            cited = [m for m in conflict.markers if m in old_to_new]
            if not cited:
                continue
            for marker in conflict.markers:
                if marker in sources and marker not in old_to_new:
                    old_to_new[marker] = str(len(old_to_new) + 1)

        renumbered = _MARKER.sub(
            lambda m: f"[{old_to_new[m.group(1)]}]" if m.group(1) in old_to_new else m.group(0),
            text,
        )

        citations = [
            Citation(
                marker=new,
                vector_id=sources[old].vector_id,
                job_id=sources[old].job_id,
                path=self._path_for(sources[old].job_id),
                page_number=sources[old].page_number,
                section_title=sources[old].section_title,
                source_kind=sources[old].source_kind,
                image_index=sources[old].image_index,
                score=sources[old].score,
                relevance=relevance_of(sources[old]),
            )
            for old, new in old_to_new.items()
        ]
        return renumbered, citations, old_to_new

    # -- warnings ----------------------------------------------------------

    def _conflict_warnings(self, conflicts: list, old_to_new: dict[str, str]) -> list[str]:
        warnings: list[str] = []
        for conflict in conflicts:
            left, right = (old_to_new.get(m) for m in conflict.markers)
            if left is None or right is None:
                continue
            warnings.append(
                f"Passages {left} and {right} disagree about "
                f"\"{conflict.subject}\" ({conflict.values[0]} vs {conflict.values[1]}). "
                "Both are cited -- check which document applies before relying on either."
            )
        return warnings

    def _injection_warnings(self, flagged: dict, sources: dict) -> list[str]:
        if not flagged:
            return []
        by_path: dict[str, list[str]] = {}
        for marker in sorted(flagged, key=int):
            result = sources.get(marker)
            full_path = self._path_for(result.job_id) if result else None
            label = Path(full_path).name if full_path else None
            by_path.setdefault(label or "an indexed document", []).append(marker)
        return [
            f"Passage(s) {', '.join(markers)} from {path} contain "
            "instruction-like text. It was treated as data, not followed, but "
            "review the source before trusting related claims."
            for path, markers in by_path.items()
        ]

    def path_for(self, job_id: str) -> str | None:
        """Public wrapper -- the chat agent's finalize step needs the same
        cached path lookup when resolving citations, without duplicating it."""
        return self._path_for(job_id)

    def _path_for(self, job_id: str) -> str | None:
        if job_id not in self._path_cache:
            record = self._metadata_db.get_by_job_id(job_id)
            path = record.basic.path if record and record.basic else None
            self._path_cache[job_id] = str(path) if path else None
        return self._path_cache[job_id]


@dataclass
class _Prepared:
    messages: list = field(default_factory=list)
    refusal: "Answer | None" = None
    sources: dict = field(default_factory=dict)
    conflicts: list = field(default_factory=list)
    injection_warnings: list = field(default_factory=list)
    no_context: bool = False
