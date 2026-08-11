"""Rewrites a context-dependent follow-up into a standalone retrieval query.

Retrieval runs on the question's own text, with no memory of the
conversation. A follow-up like "So, is it computationally intensive?" carries
no keywords a retriever can act on -- "it" means nothing to embedding
similarity or BM25. The *answering* model sees the full chat history and
resolves "it" fine on its own (see prompt_builder.py), but that happens
*after* retrieval already ran on the wrong query and pulled the wrong (or no)
passages. This exists to close that gap: rewrite the follow-up into a
self-contained question before it reaches the retriever, so "it" becomes
whatever it actually refers to.

The rewritten query is used for retrieval ONLY. The original question is
still what's shown to the user, persisted, and sent to the answering model as
the current turn -- this never touches those.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from omnifile.modules.shared.schemas import Message, Role, TextContent

if TYPE_CHECKING:
    from omnifile.modules.generation.contracts.llm_client import LLMClient

_INSTRUCTION = (
    "Rewrite the follow-up question below as a standalone question that "
    "includes whatever context from the conversation is needed to understand "
    "it on its own -- resolve pronouns and implicit references (\"it\", "
    "\"that\", \"the second one\") to what they actually mean. Do not answer "
    "the question. Reply with ONLY the rewritten question, nothing else."
)


class QueryCondenser:
    """Wraps the same LLMClient AnswerService already has -- no separate
    provider/config, this is just a different prompt over the same model."""

    def __init__(self, llm_client: "LLMClient") -> None:
        self._llm = llm_client

    def condense(self, question: str, history: list[Message]) -> str:
        """``history`` empty -> the question is already standalone, return it
        unchanged (no wasted LLM call on every single-turn/first question).
        A condensation failure (provider error, empty reply) falls back to
        the original question rather than breaking the whole answer -- a
        slightly worse retrieval query is far better than no answer at all.
        """
        if not history:
            return question

        transcript = "\n".join(
            f"{'User' if m.role == Role.USER else 'Assistant'}: "
            f"{' '.join(b.text for b in m.content if isinstance(b, TextContent))}"
            for m in history
        )
        prompt = (
            f"{_INSTRUCTION}\n\nConversation so far:\n{transcript}\n\n"
            f"Follow-up question: {question}\n\nStandalone question:"
        )
        messages = [Message(role=Role.USER, content=[TextContent(text=prompt)])]
        try:
            rewritten = self._llm.generate(messages).text.strip()
        except Exception:  # noqa: BLE001 - a worse retrieval query beats no answer
            return question
        return rewritten or question
