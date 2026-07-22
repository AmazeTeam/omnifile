"""Assemble the messages sent to the LLM.

Modality-agnostic on purpose: it arranges the system instructions, the user
question, and whatever context blocks the ContextBuilder produced -- it never
inspects the block types, so it is unchanged when images arrive.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from omnifile.modules.shared.schemas import Message, Role, TextContent

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import ContentBlock

# The grounding contract: answer only from the provided context, and cite. The
# "say you don't know" clause is what stops the model answering from parametric
# knowledge when retrieval found nothing relevant.
_SYSTEM_PROMPT = (
    "You are a question-answering assistant for a document search system. "
    "Answer the user's question using ONLY the numbered context passages "
    "provided. Cite every claim with the bracketed number of the passage it "
    "came from, like [1] or [2]. If the context does not contain the answer, "
    "say you don't know based on the indexed documents -- do not answer from "
    "general knowledge and do not invent citations."
)


class PromptBuilder:
    def build(
        self, question: str, context_blocks: list["ContentBlock"]
    ) -> list[Message]:
        """system + (context passages, then the question) -> messages."""
        user_content: list["ContentBlock"] = [
            TextContent(text="Context passages:"),
            *context_blocks,
            TextContent(text=f"Question: {question}"),
        ]
        return [
            Message(role=Role.SYSTEM, content=[TextContent(text=_SYSTEM_PROMPT)]),
            Message(role=Role.USER, content=user_content),
        ]
