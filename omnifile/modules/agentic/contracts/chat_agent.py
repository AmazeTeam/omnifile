"""IChatAgent: the stable public port for the tool-calling chat.

Same ``answer()``/``stream()`` shape AnswerService already exposes to
``/ask`` (question, chat_id, scope_job_ids in; an answer out) -- a low-
friction swap at the route layer once Phase 5 rewires ``/ask`` to this
instead. See docs/agentic/chat_agent_interfaces.md §1.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import Citation


@dataclass
class ChatAnswer:
    """The chat agent's answer for one turn, plus anything the API/UI needs
    beyond plain text -- currently only a pending organization plan, if the
    model called propose_organization this turn."""

    text: str
    citations: "list[Citation]" = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # {"kind": "organization_plan", "planId": ..., "folder": ..., "folders": [...], ...}
    # -- see propose_organization_tool.py. None on any turn that didn't
    # propose one.
    pending_action: dict | None = None


@dataclass
class ChatStreamEvent:
    """One increment of a streamed turn -- either a chunk of the final answer
    text, or a live look at a tool call as the agent<->tools loop runs.

    ``kind`` discriminates which fields are populated:

    - ``"delta"``: ``text`` only -- a piece of the finished answer (see the
      streaming-simplification note below).
    - ``"tool_call"``: the model just asked to call a tool. ``tool_call_id``/
      ``tool_name``/``tool_arguments`` describe the request; nothing has run
      yet.
    - ``"tool_result"``: that tool call finished. ``tool_call_id``/
      ``tool_name`` match the ``"tool_call"`` event that preceded it;
      ``tool_summary`` is a short, human-readable outcome (e.g. "Found 3
      results"), never the raw passage text -- see chat_nodes.py's
      ``_summarize_result``.

    Emitted directly from LangGraph's own per-step ``stream()`` (see
    ``ChatAgent.stream()``), so ``tool_call``/``tool_result`` arrive live,
    while the turn is still running -- this is what lets a UI show "Searching
    your documents..." before the answer exists, the way Claude Code shows a
    tool invocation before its result.
    """

    kind: str
    text: str = ""
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_arguments: dict | None = None
    tool_summary: str | None = None


@dataclass
class StreamedChatAnswer:
    """``tool_call``/``tool_result`` events are genuinely live (see
    ChatStreamEvent). Only the final answer's ``"delta"`` events are not real
    incremental provider tokens -- the tool-calling loop's *last* LLM call
    (the one with no further tool_calls) still resolves as a single blocking
    response before anything downstream of it can be shown (§3 of the
    interfaces doc: `LLMClient.stream()` has no `tools` parameter, so a
    tool-calling turn cannot be token-streamed through the current port).
    That final text is chunked into word-sized deltas so the wire contract
    stays uniform. Documented v1 simplification, not a bug."""

    _deltas: "Iterator[ChatStreamEvent]"
    answer: "ChatAnswer | None" = None

    def __iter__(self) -> "Iterator[ChatStreamEvent]":
        return self._deltas


class IChatAgent(ABC):
    @abstractmethod
    def answer(
        self, question: str, top_k: int | None = None, chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> ChatAnswer:
        """Run the tool-calling loop to completion; return the final answer.
        ``top_k``, when given, overrides ChatAgentConfig.search_top_k for any
        search call this turn makes -- same meaning AnswerService's ``top_k``
        had, just no longer forced to run at all."""

    @abstractmethod
    def stream(
        self, question: str, top_k: int | None = None, chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> StreamedChatAnswer:
        """Same, but the finished answer's text arrives as chunked deltas --
        see StreamedChatAnswer's docstring for why this isn't true token
        streaming yet."""
