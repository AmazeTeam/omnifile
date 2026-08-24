"""Turn-wide citation bookkeeping for the chat agent.

Each ``search`` tool call returns its own LOCAL markers ("1".."n" over its own
results). If the model calls search more than once in a turn, those local
numbers collide -- the second call's "[1]" means something different from the
first's. The ``tools`` graph node re-keys every result into ONE globally
unique, turn-wide pool as results come in (see chat_nodes.py), so the model
always sees non-colliding numbers no matter how many times it searches.

This module holds the two mechanical pieces of that: rewriting markers in
already-produced text, and -- once the model's final answer is in -- turning
the markers it actually used into display-order Citations, the same way
RagAnswerer._renumber_and_resolve does for a single retrieval (see
docs/agentic/chat_agent_plan.md §4).
"""
from __future__ import annotations

import re
from typing import Callable

from omnifile.modules.shared.schemas import Citation

_MARKER = re.compile(r"\[(\d+)\]")


def remap_markers(text: str, mapping: dict[str, str]) -> str:
    """Rewrite "[n]" markers in ``text`` using ``mapping`` (local -> global).
    A marker with no entry in ``mapping`` is left untouched."""
    return _MARKER.sub(
        lambda m: f"[{mapping[m.group(1)]}]" if m.group(1) in mapping else m.group(0),
        text,
    )


def renumber_for_display(
    text: str,
    pool: dict[str, dict],
    path_resolver: "Callable[[str], str | None]",
) -> tuple[str, list[Citation], dict[str, str]]:
    """Rewrite the pool's global markers to reading order, and resolve the
    ones actually cited into Citations. Mirrors RagAnswerer's per-call version
    exactly, just reading from the turn-wide pool (plain dicts, see
    tools/search_tool.py's ``_serialize``) instead of SearchResult objects."""
    old_to_new: dict[str, str] = {}
    for marker in _MARKER.findall(text):
        if marker in pool and marker not in old_to_new:
            old_to_new[marker] = str(len(old_to_new) + 1)

    renumbered = remap_markers(text, old_to_new)

    citations = [
        Citation(
            marker=new,
            vector_id=pool[old]["vector_id"],
            job_id=pool[old]["job_id"],
            path=path_resolver(pool[old]["job_id"]),
            page_number=pool[old].get("page_number"),
            section_title=pool[old].get("section_title"),
            source_kind=pool[old].get("source_kind", "text"),
            image_index=pool[old].get("image_index", -1),
            score=pool[old].get("score", 0.0),
            relevance=pool[old].get("relevance"),
        )
        for old, new in old_to_new.items()
    ]
    return renumbered, citations, old_to_new
