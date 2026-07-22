"""Turn retrieved search results into model-ready context blocks.

This is the modality-aware seam: today it emits TextContent for each chunk;
when image chunks exist, this is where a retrieved image becomes an image block
(gated on ``capabilities.supports_images``). It also owns the context budget --
the reason LLMCapabilities.max_context exists.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from omnifile.modules.shared.schemas import ContentBlock, TextContent

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import LLMCapabilities, SearchResult

# Rough chars-per-token for budgeting. Deliberately crude: a slight
# over-estimate keeps us safely under the real context window without a
# tokenizer dependency.
_CHARS_PER_TOKEN = 4


@dataclass
class BuiltContext:
    """Context blocks plus the marker -> SearchResult map used to build citations."""

    blocks: list[ContentBlock]
    sources: dict[str, "SearchResult"]  # marker (e.g. "1") -> result


class ContextBuilder:
    def __init__(self, capabilities: "LLMCapabilities") -> None:
        self._capabilities = capabilities

    def build(self, results: list["SearchResult"]) -> BuiltContext:
        """Pack the best-ranked results into blocks within the token budget.

        Results are assumed best-first (the search service ranks them). We add
        them in order and stop once the budget is spent, so low-ranked chunks are
        dropped rather than truncated mid-sentence.
        """
        budget = self._capabilities.max_context
        used = 0
        blocks: list[ContentBlock] = []
        sources: dict[str, "SearchResult"] = {}

        for position, result in enumerate(results, start=1):
            marker = str(position)
            # Each chunk is labelled so the model can cite it as "[n]" and we can
            # resolve that marker back to a document location afterwards.
            rendered = f"[{marker}] {result.text}"
            cost = max(1, len(rendered) // _CHARS_PER_TOKEN)
            if used + cost > budget and blocks:
                break  # keep at least one chunk even if it alone exceeds budget
            blocks.append(TextContent(text=rendered))
            sources[marker] = result
            used += cost

        return BuiltContext(blocks=blocks, sources=sources)
