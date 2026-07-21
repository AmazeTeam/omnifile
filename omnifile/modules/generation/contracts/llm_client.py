"""Provider-agnostic LLM port.

The generation layer depends on this interface, never on a concrete SDK, so the
provider (Groq, Ollama, or anything else) is swappable behind it -- matching the
"AI provider agnostic" constraint in docs/components/agentic.md.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

from omnifile.modules.shared.schemas import Answer, Delta, LLMCapabilities, Message


class LLMClient(ABC):
    """A chat-style LLM: messages in, an answer out (whole or streamed)."""

    @property
    @abstractmethod
    def capabilities(self) -> LLMCapabilities:
        """What this configured model/adapter supports (context size, images...)."""

    @abstractmethod
    def generate(self, messages: list[Message]) -> Answer:
        """Produce a complete answer for the given messages."""

    @abstractmethod
    def stream(self, messages: list[Message]) -> Iterator[Delta]:
        """Yield the answer incrementally. The caller accumulates the text."""
