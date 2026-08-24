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
    from omnifile.modules.shared.schemas import Citation, Delta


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
class StreamedChatAnswer:
    """See RagAnswerer.StreamedAnswer -- same shape, same reason: the tool-
    calling loop resolves before any text reaches the caller (§3 of the
    interfaces doc: an in-progress tool-calling turn is not token-streamable
    through the current LLMClient port), so this yields the finished answer's
    text chunked, not truly incremental provider tokens. Documented v1
    simplification, not a bug."""

    _deltas: "Iterator[Delta]"
    answer: "ChatAnswer | None" = None

    def __iter__(self) -> "Iterator[Delta]":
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
