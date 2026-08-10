"""Turn retrieved search results into model-ready context blocks.

This is the modality-aware seam: today it emits TextContent for each chunk;
when image chunks exist, this is where a retrieved image becomes an image block
(gated on ``capabilities.supports_images``). It also owns the context budget --
the reason LLMCapabilities.max_context exists.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from omnifile.modules.generation.domain.injection import (
    detect_injection,
    sanitize_untrusted_text,
)
from omnifile.modules.shared.schemas import ContentBlock, TextContent

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import LLMCapabilities, SearchResult

# Rough chars-per-token for budgeting. Deliberately crude: a slight
# over-estimate keeps us safely under the real context window without a
# tokenizer dependency.
_CHARS_PER_TOKEN = 4


@dataclass
class BuiltContext:
    """Context blocks plus the marker -> SearchResult map used to build citations.

    ``flagged`` records which included passages contained instruction-like text,
    as marker -> pattern labels. Advisory only: the passage is still sent to the
    model in full (a document discussing prompt injection is legitimate content,
    and dropping evidence on a regex match would be its own integrity bug).
    """

    blocks: list[ContentBlock]
    sources: dict[str, "SearchResult"]  # marker (e.g. "1") -> result
    flagged: dict[str, list[str]] = field(default_factory=dict)


class ContextBuilder:
    def __init__(
        self, capabilities: "LLMCapabilities", hardened: bool = True
    ) -> None:
        """``hardened=False`` skips sanitising and flagging (test-mode demo only).

        The demo has to disable this half too: leaving sanitising on while the
        prompt fence is off would show a half-protected system that has never
        existed, and would understate what the hardening actually prevents.
        """
        self._capabilities = capabilities
        self._hardened = hardened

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
        flagged: dict[str, list[str]] = {}

        for position, result in enumerate(results, start=1):
            marker = str(position)
            # Retrieved text is attacker-controllable, so it is defanged here --
            # at the boundary where it first becomes prompt content -- rather
            # than trusting every downstream caller to remember. Only forged
            # delimiters change; the prose the model reasons over is intact, so
            # citations still quote what the document actually says.
            safe_text = (
                sanitize_untrusted_text(result.text) if self._hardened else result.text
            )
            labels = detect_injection(safe_text) if self._hardened else []
            if labels:
                flagged[marker] = labels
            # Each chunk is labelled so the model can cite it as "[n]" and we can
            # resolve that marker back to a document location afterwards.
            rendered = f"[{marker}] {safe_text}"
            cost = max(1, len(rendered) // _CHARS_PER_TOKEN)
            if used + cost > budget and blocks:
                break  # keep at least one chunk even if it alone exceeds budget
            blocks.append(TextContent(text=rendered))
            sources[marker] = result
            used += cost

        # A passage dropped by the budget was never shown to the model, so its
        # flag would warn about text that had no chance to influence anything.
        flagged = {m: labels for m, labels in flagged.items() if m in sources}
        return BuiltContext(blocks=blocks, sources=sources, flagged=flagged)
