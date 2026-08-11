"""QueryCondenser: rewrites a context-dependent follow-up into a standalone
retrieval query. Pure logic against a fake LLM -- no network."""
from __future__ import annotations

from typing import Iterator

from omnifile.modules.generation.application.query_condenser import QueryCondenser
from omnifile.modules.generation.contracts.llm_client import LLMClient
from omnifile.modules.shared.schemas import (
    Answer,
    Delta,
    LLMCapabilities,
    Message,
    Role,
    TextContent,
)


class FakeLLM(LLMClient):
    def __init__(self, scripted: str) -> None:
        self._scripted = scripted
        self.seen_messages: list[Message] | None = None

    @property
    def capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(max_context=6000)

    def generate(self, messages: list[Message]) -> Answer:
        self.seen_messages = messages
        return Answer(text=self._scripted, finish_reason="stop")

    def stream(self, messages: list[Message]) -> Iterator[Delta]:
        raise NotImplementedError


def _history() -> list[Message]:
    return [
        Message(role=Role.USER, content=[TextContent(text="How can we compute the motion flow?")]),
        Message(
            role=Role.ASSISTANT,
            content=[TextContent(text="Motion flow is computed via optical flow [1].")],
        ),
    ]


def test_no_history_returns_the_question_unchanged_and_skips_the_llm_call():
    llm = FakeLLM("SHOULD NOT BE USED")
    condenser = QueryCondenser(llm)
    result = condenser.condense("What is X?", [])
    assert result == "What is X?"
    assert llm.seen_messages is None


def test_with_history_returns_the_rewritten_standalone_question():
    llm = FakeLLM("Is computing motion flow computationally intensive?")
    condenser = QueryCondenser(llm)
    result = condenser.condense("So, is it computationally intensive?", _history())
    assert result == "Is computing motion flow computationally intensive?"
    # The prompt actually sent includes both turns of history and the
    # follow-up, so the rewrite has what it needs to resolve "it".
    prompt_text = llm.seen_messages[0].content[0].text
    assert "How can we compute the motion flow?" in prompt_text
    assert "Motion flow is computed via optical flow" in prompt_text
    assert "So, is it computationally intensive?" in prompt_text


def test_llm_failure_falls_back_to_the_original_question():
    class FailingLLM(LLMClient):
        @property
        def capabilities(self) -> LLMCapabilities:
            return LLMCapabilities(max_context=6000)

        def generate(self, messages: list[Message]) -> Answer:
            raise RuntimeError("provider error")

        def stream(self, messages: list[Message]) -> Iterator[Delta]:
            raise NotImplementedError

    condenser = QueryCondenser(FailingLLM())
    result = condenser.condense("So, is it computationally intensive?", _history())
    assert result == "So, is it computationally intensive?"


def test_empty_rewrite_falls_back_to_the_original_question():
    condenser = QueryCondenser(FakeLLM("   "))
    result = condenser.condense("So, is it computationally intensive?", _history())
    assert result == "So, is it computationally intensive?"
