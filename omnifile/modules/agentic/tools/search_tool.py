"""SearchTool: the chat agent's only read path into the indexed documents.

Wraps RagAnswerer.retrieve() -- condense, relevance-gated search, build
context -- and nothing past it. It does NOT call the LLM to synthesize an
answer and does NOT run grounding validation: those happen once, on the chat
agent's own final text, against the pooled sources from every search call in
the turn (see docs/agentic/chat_agent_plan.md §4 and
docs/agentic/chat_agent_interfaces.md §4/§8).

Markers in ``text``/``payload["sources"]`` are LOCAL to this one call
("1".."n" over its own results). A caller merging several calls' sources into
one turn-wide pool must re-key them before trusting a marker as globally
unique -- see the chat graph's ``tools`` node, which does exactly that.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from omnifile.modules.agentic.contracts.tool import ITool
from omnifile.modules.retrieval.domain.relevance import relevance_of
from omnifile.modules.shared.schemas import ToolDefinition, ToolResult

if TYPE_CHECKING:
    from omnifile.modules.generation.application.rag_answerer import RagAnswerer
    from omnifile.modules.shared.schemas import Message

_DEFINITION = ToolDefinition(
    name="search",
    description=(
        "Search the user's indexed documents for information relevant to "
        "their question. Call this only when answering requires looking at "
        "their files -- not for greetings, small talk, or anything you can "
        "answer without them. Returns numbered passages you must cite as "
        "[1], [2], etc. when you use them in your answer."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to search for -- a self-contained question or topic.",
            },
        },
        "required": ["query"],
    },
)


class SearchTool(ITool):
    name = "search"
    description = _DEFINITION.description

    def __init__(
        self,
        rag_answerer: "RagAnswerer",
        history: "list[Message] | None" = None,
        scope_job_ids: list[str] | None = None,
        top_k: int = 5,
    ) -> None:
        """``history`` and ``scope_job_ids`` are bound per chat request (they
        are session state, not something the LLM supplies as an argument) --
        the factory constructs a fresh SearchTool per turn with these already
        resolved, mirroring how AnswerService resolves them before building
        its prompt today."""
        self._rag = rag_answerer
        self._history = history or []
        self._scope_job_ids = scope_job_ids
        self._top_k = top_k

    def definition(self) -> ToolDefinition:
        return _DEFINITION

    def run(self, query: str = "", **_ignored: Any) -> ToolResult:
        retrieved = self._rag.retrieve(
            query, top_k=self._top_k, history=self._history, scope_job_ids=self._scope_job_ids
        )
        if retrieved.refusal is not None:
            return ToolResult(
                call_id="", name=self.name, content=retrieved.refusal.text,
                payload={"sources": {}, "conflicts": [], "injection_warnings": []},
            )
        return ToolResult(
            call_id="",
            name=self.name,
            content=retrieved.text,
            payload={
                "sources": {
                    marker: _serialize(marker, result)
                    for marker, result in retrieved.sources.items()
                },
                "conflicts": retrieved.conflicts,
                "injection_warnings": retrieved.injection_warnings,
            },
        )


def _serialize(marker: str, result) -> dict:
    """The pieces the chat agent needs to build a Citation later, once the
    final text is known and markers are resolved -- see Citation in
    modules/shared/schemas.py, which this mirrors field-for-field."""
    return {
        "marker": marker,
        "vector_id": result.vector_id,
        "job_id": result.job_id,
        "page_number": result.page_number,
        "section_title": result.section_title,
        "source_kind": result.source_kind,
        "image_index": result.image_index,
        "score": result.score,
        "relevance": relevance_of(result),
    }
