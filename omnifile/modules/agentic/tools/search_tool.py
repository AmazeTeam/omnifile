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

Filters: the model may optionally narrow a call by file type, size, dates, or
folder -- the exact same closed vocabulary GET /search/filters already
exposes to the frontend (modules/retrieval/domain/filter_registry.py). This
is the "future LLM tool-calling integration" that registry's own docstring
flagged as explicitly out of scope when it was built; it is in scope here.
The tool definition below is generated FROM the registry, not hand-written,
so a new filterable field added there is usable by the model with no change
in this file.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from omnifile.modules.agentic.contracts.tool import ITool
from omnifile.modules.retrieval.domain.filter_registry import (
    FILTER_REGISTRY,
    build_filter_clause,
)
from omnifile.modules.retrieval.domain.relevance import relevance_of
from omnifile.modules.shared.schemas import ToolDefinition, ToolResult

if TYPE_CHECKING:
    from omnifile.modules.generation.application.rag_answerer import RagAnswerer
    from omnifile.modules.shared.schemas import FilterClause, Message

# Only pre-fusion-resolvable fields are offered -- source_type is listed in
# FILTER_REGISTRY purely for GET /search/filters' discovery response (see
# that registry's own docstring); a FilterClause naming it is rejected by
# Query.__post_init__. Excluding it here means the model never has a reason
# to try it in the first place, rather than relying on that rejection.
_FILTERABLE_FIELDS = {
    name: spec for name, spec in FILTER_REGISTRY.items() if spec.resolves_pre_fusion
}


def _field_description(spec) -> str:
    operators = ", ".join(op.value for op in spec.operators)
    line = f'"{spec.name}" ({spec.value_type.value}, operators: {operators}) -- {spec.description}'
    if spec.options_resolver is not None:
        # Only "extension" has a resolver among pre-fusion fields, and its
        # resolver ignores the MetadataDB it's typed to take (see
        # filter_registry.py's _extension_options) -- same `None` FilterClause
        # itself already passes when validating a STRING_ENUM value.
        options = ", ".join(opt.value for opt in spec.options_resolver(None))
        line += f" Known values: {options}."
    return line


def _filters_description() -> str:
    lines = [_field_description(spec) for spec in _FILTERABLE_FIELDS.values()]
    return (
        "Optional filters to narrow the search before ranking, e.g. by file "
        "type, size, modified/indexed date, or folder. Each filter is "
        '{"field", "operator", "value"}. DATETIME values are ISO-8601 strings '
        '(e.g. "2024-01-01"). "between" takes a 2-item [low, high] value; "in" '
        'takes a list; other operators take a single value. Only use a filter '
        "when the user's own words ask for one (a file type, a size, a date "
        "range, a folder) -- do not filter a plain content question. Fields:\n"
        + "\n".join(f"- {line}" for line in lines)
    )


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
            "filters": {
                "type": "array",
                "description": _filters_description(),
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string", "enum": sorted(_FILTERABLE_FIELDS)},
                        "operator": {"type": "string"},
                        "value": {},
                    },
                    "required": ["field", "operator", "value"],
                },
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

    def run(
        self, query: str = "", filters: "list[dict] | None" = None, **_ignored: Any
    ) -> ToolResult:
        try:
            clauses = _build_clauses(filters)
        except (ValueError, KeyError, TypeError) as exc:
            # A malformed filter is the model's mistake, not a system error --
            # hand back a message it can act on (drop or fix the filter and
            # retry) rather than raising into the generic "Tool 'x' failed"
            # path the chat graph's tools node uses for genuine failures.
            return ToolResult(
                call_id="", name=self.name,
                content=f"Invalid filter, search not run: {exc} "
                f"Valid fields: {sorted(_FILTERABLE_FIELDS)}.",
                payload=None,
            )

        retrieved = self._rag.retrieve(
            query, top_k=self._top_k, history=self._history,
            scope_job_ids=self._scope_job_ids, filters=clauses,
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


def _build_clauses(filters: "list[dict] | None") -> "list[FilterClause] | None":
    if not filters:
        return None
    clauses = []
    for f in filters:
        field = f["field"]
        # Checked against THIS tool's offered set, not FILTER_REGISTRY
        # directly -- source_type is a valid registry entry (for GET
        # /search/filters' discovery response) but not a pre-fusion one, and
        # would otherwise fail two calls deeper, inside Query.__post_init__,
        # past where this function's caller can turn it into a clear message.
        if field not in _FILTERABLE_FIELDS:
            raise ValueError(f"{field!r} is not a filterable field.")
        clauses.append(build_filter_clause(field, f["operator"], f["value"]))
    return clauses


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
