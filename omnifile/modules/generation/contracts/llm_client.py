"""Provider-agnostic LLM port.

The generation layer depends on this interface, never on a concrete SDK, so the
provider (Groq, Ollama, or anything else) is swappable behind it -- matching the
"AI provider agnostic" constraint in docs/components/agentic.md.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

from omnifile.modules.shared.schemas import (
    Answer,
    Delta,
    LLMCapabilities,
    Message,
    ToolDefinition,
)


class LLMClient(ABC):
    """A chat-style LLM: messages in, an answer out (whole or streamed)."""

    @property
    @abstractmethod
    def capabilities(self) -> LLMCapabilities:
        """What this configured model/adapter supports (context size, images...)."""

    @abstractmethod
    def generate(
        self, messages: list[Message], tools: list[ToolDefinition] | None = None
    ) -> Answer:
        """Produce a complete answer for the given messages.

        ``tools=None`` behaves exactly as before. When given, the returned
        ``Answer`` may carry ``tool_calls`` instead of (or alongside) text --
        callers must check ``Answer.tool_calls`` before treating ``text`` as
        final. Passing tools to a client whose ``capabilities.supports_tools``
        is False is the caller's error to avoid, not this method's to guard --
        see ``LLMCapabilities.supports_tools``.
        """

    @abstractmethod
    def stream(self, messages: list[Message]) -> Iterator[Delta]:
        """Yield the answer incrementally. The caller accumulates the text.

        No ``tools`` parameter: tool-calling turns are not streamed token by
        token (see docs/agentic/chat_agent_interfaces.md §3) -- a caller that
        needs both streams the final synthesized answer only, after the
        tool-calling loop (driven via ``generate``) has already resolved.
        """
